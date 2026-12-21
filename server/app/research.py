"""Finding a passage's connections in the research literature: the tools the agent
calls, and nothing else. Every link a connection carries comes out of here (PLAN
invariant 4): the model may pass such a link on, never make one up.

Two open catalogues, read over HTTP with nothing but the standard library:

- OpenAlex (`api.openalex.org`): search, a work's references and the works citing
  it. Generous without a key, so it is the first source and the fallback.
- Semantic Scholar (`api.semanticscholar.org`): the same, plus the *contexts* in
  which a citing paper mentions the one cited (the sentences around a citation),
  which is what an "echo" is. Without a key it is rate-limited for everyone at
  once, so a 429 is retried with a pause and then given up.

A paper is named to the agent by an opaque id: `oa:W…` (OpenAlex) or `s2:…`
(Semantic Scholar). Answers are cached for the server's lifetime: a catalogue's
entry for a paper does not change while the app is open.
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import secrets
from .secrets import KeychainUnavailable

OPENALEX = "https://api.openalex.org"
S2 = "https://api.semanticscholar.org/graph/v1"
TIMEOUT = 20  # seconds per request
PAUSES = (2, 5, 10)  # before each retry of a rate-limited Semantic Scholar call
LIMIT = 8  # works a search returns
CITATIONS = 40  # citing works read, the most cited ones first
ABSTRACT = 300  # characters of an abstract shown to the agent
CONTEXTS = 3  # sentences a citing paper is quoted by
CACHE_SIZE = 200

_cache: dict[tuple, dict] = {}


S2_KEY = "semantic-scholar:api-key"  # in the keychain; set from Settings


def api_key() -> str | None:
    """The reader's Semantic Scholar key: the one set in Settings, else R4D_S2_API_KEY."""
    try:
        stored = (secrets.get_secret(S2_KEY) or "").strip()
    except KeychainUnavailable:
        stored = ""
    return stored or os.environ.get("R4D_S2_API_KEY", "").strip() or None


class Unavailable(Exception):
    """A catalogue could not be asked (down, rate-limited, or the id is unknown)."""


def _get(url: str, params: dict, headers: dict | None = None) -> dict:
    query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    request = urllib.request.Request(
        f"{url}?{query}",
        headers={"User-Agent": "Research4Dummies/0.1", "Accept": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise Unavailable("No such paper in this catalogue.") from exc
        if exc.code == 429:
            raise Unavailable("rate-limited") from exc
        raise Unavailable(f"The catalogue answered {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise Unavailable(f"The catalogue could not be reached: {exc}") from exc


def _s2(path: str, params: dict) -> dict:
    """A Semantic Scholar call, retried with a pause while it says to wait."""
    headers = {"x-api-key": api_key()} if api_key() else None
    for pause in (0, *PAUSES):
        if pause:
            time.sleep(pause)
        try:
            return _get(f"{S2}{path}", params, headers)
        except Unavailable as exc:
            if str(exc) != "rate-limited":
                raise
    # still rate-limited after the last pause: said so, not a silent None
    raise Unavailable("rate-limited")


def _names(authors: list[dict], key: str) -> str:
    names = [(author.get("author") or author).get(key) for author in authors]
    names = [name for name in names if name]
    if len(names) > 3:
        return f"{'; '.join(names[:3])} et al."
    return "; ".join(names)


def _cut(text: str | None, limit: int) -> str | None:
    if not text:
        return None
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _doi_of(work: dict) -> str | None:
    """An OpenAlex work's DOI, bare (the catalogue gives it as a link)."""
    return (work.get("doi") or "").removeprefix("https://doi.org/") or None


def _link(doi: str | None, arxiv: str | None, fallback: str) -> str:
    """Where the reader can open the paper: its DOI, else its arXiv page, else the catalogue's."""
    if doi:
        return f"https://doi.org/{doi}"
    if arxiv:
        return f"https://arxiv.org/abs/{arxiv}"
    return fallback


def _oa_item(work: dict, url: str | None = None) -> dict:
    doi = _doi_of(work)
    inverted = work.get("abstract_inverted_index") or {}
    words = sorted(((pos, word) for word, places in inverted.items() for pos in places))
    return {
        "paper_id": "oa:" + work["id"].rsplit("/", 1)[-1],
        "doi": doi,
        "title": work.get("title") or work.get("display_name") or "Untitled",
        "authors": _names(work.get("authorships") or [], "display_name"),
        "year": work.get("publication_year"),
        "url": url or _link(doi, None, work.get("id") or work.get("primary_location", {}).get("landing_page_url") or ""),
        "abstract": _cut(" ".join(word for _, word in words), ABSTRACT),
        "cited_by": work.get("cited_by_count"),
    }


def _s2_item(paper: dict, contexts: list | None = None) -> dict:
    outer = paper.get("citingPaper") or paper.get("citedPaper") or paper
    ids = outer.get("externalIds") or {}
    url = _link(ids.get("DOI"), ids.get("ArXiv"), f"https://www.semanticscholar.org/paper/{outer.get('paperId', '')}")
    item = {
        "paper_id": "s2:" + outer["paperId"],
        "title": outer.get("title") or "Untitled",
        "authors": _names(outer.get("authors") or [], "name"),
        "year": outer.get("year"),
        "url": url,
        "abstract": _cut(outer.get("abstract"), ABSTRACT),
        "cited_by": outer.get("citationCount"),
    }
    if contexts is not None:
        item["contexts"] = [_cut(c, ABSTRACT) for c in contexts[:CONTEXTS] if c]
        item["intents"] = paper.get("intents") or []
    return item


def _cached(key: tuple, fetch):
    if key not in _cache:
        if len(_cache) >= CACHE_SIZE:
            _cache.clear()
        _cache[key] = fetch()
    return _cache[key]


def find_paper(title: str) -> dict:
    """The catalogue's candidates for a paper's title, the closest match first."""
    def fetch():
        data = _get(
            f"{OPENALEX}/works",
            {"search": title, "per-page": 5, "select": "id,doi,title,publication_year,authorships,cited_by_count"},
        )
        return {"candidates": [_oa_item(w) for w in data["results"]]}
    return _cached(("find", title.lower().strip()), fetch)


def search(query: str, year_from: int | None = None, year_to: int | None = None) -> dict:
    """Works matching a query, optionally within a range of years (the reader chooses
    "before" or "after" a paper with it)."""
    years = f"{year_from or ''}-{year_to or ''}"

    def fetch():
        data = _get(
            f"{OPENALEX}/works",
            {
                "search": query,
                "filter": f"publication_year:{years}" if year_from or year_to else None,
                "sort": "cited_by_count:desc",
                "per-page": LIMIT,
                "select": "id,doi,title,publication_year,authorships,cited_by_count,abstract_inverted_index,primary_location",
            },
        )
        return {"query": query, "results": [_oa_item(w) for w in data["results"]]}
    return _cached(("search", query.lower().strip(), year_from, year_to), fetch)


def _doi_of_oa(key: str) -> str | None:
    work = _get(f"{OPENALEX}/works/{key}", {"select": "doi"})
    return _doi_of(work)


def _openalex_graph(paper_id: str, citing: bool) -> list[dict]:
    select = "id,doi,title,publication_year,authorships,cited_by_count,abstract_inverted_index,primary_location"
    if citing:
        data = _get(f"{OPENALEX}/works", {"filter": f"cites:{paper_id}", "sort": "cited_by_count:desc", "per-page": CITATIONS, "select": select})
        return [_oa_item(w) for w in data["results"]]
    work = _get(f"{OPENALEX}/works/{paper_id}", {"select": "referenced_works"})
    out = []
    refs = work.get("referenced_works") or []
    for at in range(0, len(refs), 50):  # the catalogue reads at most 50 ids at once
        ids = "|".join(r.rsplit("/", 1)[-1] for r in refs[at : at + 50])
        data = _get(f"{OPENALEX}/works", {"filter": f"openalex_id:{ids}", "per-page": 50, "select": select})
        out += [_oa_item(w) for w in data["results"]]
    return sorted(out, key=lambda item: -(item["cited_by"] or 0))[:CITATIONS]


def _split_id(paper_id: str) -> tuple[str | None, str]:
    """An id as the tools hand it out (`oa:W…`, `s2:…`): its catalogue and its key.
    One written without a catalogue's prefix is taken as an OpenAlex id: that is the
    catalogue that names its works `W…`."""
    if not isinstance(paper_id, str):
        return None, ""
    kind, sep, key = paper_id.partition(":")
    return (kind, key) if sep else ("oa", paper_id)


def citations_of(paper_id: str) -> dict:
    """The papers citing this one. From Semantic Scholar each comes with `contexts`
    (the sentences in which it is cited) and `intents` (how: background,
    methodology, …); when that catalogue is not available, OpenAlex's list without them."""
    kind, key = _split_id(paper_id)
    if kind is None:
        raise Unavailable("No such paper in this catalogue.")

    def fetch():
        s2_id = key if kind == "s2" else f"DOI:{doi}" if (doi := _doi_of_oa(key)) else None
        if s2_id:
            try:
                data = _s2(
                    f"/paper/{s2_id}/citations",
                    {"fields": "title,authors,year,externalIds,abstract,citationCount,contexts,intents",
                     "limit": CITATIONS},
                )
                return {"source": "Semantic Scholar", "citing": [_s2_item(row, row.get("contexts")) for row in data.get("data", [])]}
            except Unavailable:
                pass
        if kind == "oa":
            return {"source": "OpenAlex", "citing": _openalex_graph(key, citing=True)}
        return {"source": "OpenAlex", "citing": []}
    return _cached(("cites", paper_id), fetch)


def references_of(paper_id: str) -> dict:
    """The papers this one cites: what shaped it."""
    kind, key = _split_id(paper_id)
    if kind is None:
        raise Unavailable("No such paper in this catalogue.")

    def fetch():
        if kind == "oa":
            return {"source": "OpenAlex", "references": _openalex_graph(key, citing=False)}
        try:
            data = _s2(f"/paper/{key}/references", {"fields": "title,authors,year,externalIds,abstract,citationCount", "limit": 100})
            return {"source": "Semantic Scholar", "references": [_s2_item(row) for row in data.get("data", [])][:CITATIONS]}
        except Unavailable:
            return {"source": "OpenAlex", "references": []}
    return _cached(("refs", paper_id), fetch)


def urls_in(result) -> set[str]:
    """Every link a tool's result carries: what a connection may cite."""
    found = set()
    if isinstance(result, dict):
        for key, value in result.items():
            if key == "url" and isinstance(value, str):
                found.add(value)
            else:
                found |= urls_in(value)
    elif isinstance(result, list):
        for value in result:
            found |= urls_in(value)
    return found
