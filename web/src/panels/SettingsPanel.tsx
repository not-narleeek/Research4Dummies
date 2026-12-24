import { useCallback, useEffect, useState } from "react";
import Toast from "../Toast";
import {
  activateProvider,
  clearS2Key,
  connectApiKey,
  connectLocal,
  disconnectProvider,
  DEFAULT_PREFERENCES,
  fetchOAuthStatus,
  fetchProviders,
  setS2Key,
  startOAuth,
  type ApiProvider,
  type CoverStyle,
  type PageMode,
  type Preferences,
  type ProviderRow,
  type ProviderType,
  type ProvidersResponse,
} from "../lib/api";

const API_PROVIDERS: { id: ApiProvider; label: string; model: string; baseUrl: string }[] = [
  { id: "anthropic", label: "Anthropic", model: "claude-sonnet-4-5", baseUrl: "" },
  { id: "glm", label: "GLM (Zhipu)", model: "glm-5.3-flash", baseUrl: "https://open.bigmodel.cn/api/paas/v4" },
  { id: "openai", label: "OpenAI", model: "gpt-5", baseUrl: "" },
  { id: "custom", label: "Custom", model: "", baseUrl: "" },
];

const GLM_BASE_URL = "https://open.bigmodel.cn/api/paas/v4";

/** GLM's endpoints: a Coding Plan key and a standard key each work on their own only. */
const GLM_ENDPOINTS = [
  { label: "bigmodel.cn · standard", url: GLM_BASE_URL },
  { label: "bigmodel.cn · Coding Plan", url: "https://open.bigmodel.cn/api/coding/paas/v4" },
  { label: "z.ai · standard", url: "https://api.z.ai/api/paas/v4" },
  { label: "z.ai · Coding Plan", url: "https://api.z.ai/api/coding/paas/v4" },
];

const CARDS: { type: ProviderType; title: string; about: string }[] = [
  {
    type: "api-key",
    title: "API key",
    about: "Anthropic, OpenAI, GLM or any OpenAI-compatible endpoint. The key is kept in the OS keychain.",
  },
  {
    type: "local",
    title: "Local model",
    about: "A model on this machine or your network that serves the OpenAI API: Ollama, llama.cpp, LM Studio.",
  },
  {
    type: "oauth-claude",
    title: "Claude subscription",
    about: "Sign in to a Claude Pro or Max account. No API key, billed to the subscription.",
  },
];

const COMPANION_GAPS = [
  { seconds: 30, label: "Every 30 seconds" },
  { seconds: 60, label: "Every minute" },
  { seconds: 120, label: "Every 2 minutes" },
  { seconds: 300, label: "Every 5 minutes" },
];

const PAGE_MODES: { id: PageMode; label: string }[] = [
  { id: "single", label: "One page" },
  { id: "double", label: "Two pages" },
  { id: "continuous", label: "Continuous scroll" },
];

const COVER_STYLES: { id: CoverStyle; label: string }[] = [
  { id: "page1", label: "Page 1" },
  { id: "art", label: "Art" },
];

const EXPLAIN_PLACEHOLDER =
  "e.g. Intuition before formalism. I know calculus and linear algebra, not measure theory. Define a symbol the first time it appears.";

/** The two strokes over a kept passage on the page, as the reader may change them. */
const COLOURS: { key: "note_color" | "worked_color"; label: string }[] = [
  { key: "note_color", label: "Note" },
  { key: "worked_color", label: "Note the agent added to" },
];

export default function SettingsPanel({
  onChanged,
  prefs,
  onPrefs,
  onReloadPrefs,
}: {
  onChanged: () => void;
  prefs: Preferences | null;
  /** Change preferences; what was changed shows once the server has them. */
  onPrefs: (change: Partial<Preferences>) => Promise<void>;
  /** Read the preferences again: after the Semantic Scholar key was stored or removed. */
  onReloadPrefs: () => Promise<void>;
}) {
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  // which connector's form is open
  const [open, setOpen] = useState<ProviderType | null>(null);

  // API key form
  const [apiProvider, setApiProvider] = useState<ApiProvider>("anthropic");
  const [apiKey, setApiKey] = useState("");
  const [apiModel, setApiModel] = useState("");
  const [apiBaseUrl, setApiBaseUrl] = useState("");

  // Local form
  const [localBaseUrl, setLocalBaseUrl] = useState("http://localhost:11434/v1");
  const [localModel, setLocalModel] = useState("");

  // OAuth
  const [oauthPolling, setOauthPolling] = useState(false);

  const [busy, setBusy] = useState<ProviderType | "s2" | null>(null);
  const [error, setErrorRaw] = useState<string | null>(null);
  // a new message restarts the toast's clock, so the time it was set travels with it
  const [errorAt, setErrorAt] = useState(0);
  const setError = (text: string | null) => {
    setErrorRaw(text);
    setErrorAt(Date.now());
  };

  // the explanation style being typed; saved once it differs from what is stored
  const [explainStyle, setExplainStyle] = useState(prefs?.explain_style ?? "");
  const [savingStyle, setSavingStyle] = useState(false);
  useEffect(() => setExplainStyle(prefs?.explain_style ?? ""), [prefs?.explain_style]);
  const styleDirty = explainStyle.trim() !== (prefs?.explain_style ?? "");

  // the Semantic Scholar key being typed; never read back once stored
  const [s2KeyInput, setS2KeyInput] = useState("");

  const reportError = (e: unknown) => setError(e instanceof Error ? e.message : String(e));

  const refresh = useCallback(async () => {
    setProviders(await fetchProviders());
  }, []);

  useEffect(() => {
    refresh().catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [refresh]);

  // Poll OAuth status every 2s while a flow is pending.
  useEffect(() => {
    if (!oauthPolling) return;
    let stop = false;
    const tick = async () => {
      while (!stop) {
        try {
          const s = await fetchOAuthStatus();
          if (stop) return;
          if (s.state === "connected" || s.state === "error") {
            setOauthPolling(false);
            await refresh();
            onChanged();
            return;
          }
        } catch {
          if (stop) return;
        }
        await new Promise<void>((r) => setTimeout(r, 2000));
      }
    };
    void tick();
    return () => {
      stop = true;
    };
  }, [oauthPolling, refresh, onChanged]);

  const run = async (kind: ProviderType, fn: () => Promise<void>, after?: () => void) => {
    setBusy(kind);
    setError(null);
    try {
      await fn();
      after?.();
      await refresh();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const row = (type: ProviderType): ProviderRow | undefined => providers?.providers.find((p) => p.type === type);
  const configured = (r?: ProviderRow) => !!r && (r.connected || !!r.detail);

  /** The API key form as opened for a provider: its model and endpoint are filled
   * in already, changed only when the reader's plan says otherwise. */
  const pickApiProvider = (id: ApiProvider) => {
    setApiProvider(id);
    const p = API_PROVIDERS.find((x) => x.id === id)!;
    setApiModel(p.model);
    setApiBaseUrl(p.baseUrl);
  };

  /** Open a connector's form with what is stored for it, or the defaults. */
  const show = (type: ProviderType) => {
    setError(null);
    const r = row(type);
    if (type === "api-key" && r?.provider) {
      setApiProvider(r.provider as ApiProvider);
      setApiModel(r.model ?? "");
      setApiBaseUrl(r.base_url ?? "");
    } else if (type === "api-key") {
      pickApiProvider(apiProvider);
    } else if (type === "local" && r?.model) {
      setLocalBaseUrl(r.base_url ?? "http://localhost:11434/v1");
      setLocalModel(r.model);
    }
    setOpen(type);
  };

  const submitApiKey = () =>
    run("api-key", async () => {
      await connectApiKey({
        provider: apiProvider,
        model: apiModel.trim(),
        base_url:
          apiProvider === "custom"
            ? apiBaseUrl.trim() || undefined
            : apiProvider === "glm"
              ? apiBaseUrl.trim() || GLM_BASE_URL
              : undefined,
        api_key: apiKey,
      });
      setApiKey("");
      setOpen(null);
    });

  const submitLocal = () =>
    run("local", async () => {
      await connectLocal({ base_url: localBaseUrl.trim(), model: localModel.trim() });
      setOpen(null);
    });

  const startOAuthFlow = async () => {
    setError(null);
    try {
      const { authorize_url } = await startOAuth();
      window.open(authorize_url, "_blank");
      setOauthPolling(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const saveExplainStyle = async () => {
    setSavingStyle(true);
    setError(null);
    try {
      await onPrefs({ explain_style: explainStyle.trim() });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSavingStyle(false);
    }
  };

  const saveS2Key = async () => {
    setBusy("s2");
    setError(null);
    try {
      await setS2Key(s2KeyInput.trim());
      setS2KeyInput("");
      await onReloadPrefs();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const removeS2Key = async () => {
    setBusy("s2");
    setError(null);
    try {
      await clearS2Key();
      await onReloadPrefs();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const api = API_PROVIDERS.find((p) => p.id === apiProvider)!;
  // an endpoint stored by hand that the list does not know stays selectable
  const glmEndpoints =
    apiProvider !== "glm" || !apiBaseUrl.trim() || GLM_ENDPOINTS.some((e) => e.url === apiBaseUrl)
      ? GLM_ENDPOINTS
      : [...GLM_ENDPOINTS, { label: apiBaseUrl, url: apiBaseUrl }];

  return (
    <div className="panel-settings">
      {error && (
        <Toast key={errorAt} kind="error" placement="sidebar" ms={8000} onGone={() => setError(null)}>
          {error}
        </Toast>
      )}

      <h2 className="settings-heading">Agent</h2>
      <p className="settings-note">
        One connected agent answers while you read. Several can stay connected; one is in use.
      </p>

      {CARDS.map(({ type, title, about }) => {
        const r = row(type);
        const isActive = providers?.active === type;
        const isConfigured = configured(r);
        return (
          <section key={type} className={`settings-card${isActive ? " in-use" : ""}`}>
            <div className="settings-card-head">
              <strong>{title}</strong>
              {isActive ? (
                <span className="badge">In use</span>
              ) : r?.connected ? (
                <span className="badge badge-quiet">Connected</span>
              ) : (
                <span className="settings-state">Not connected</span>
              )}
            </div>
            <p className="settings-note">{about}</p>
            {r?.connected && (r.model || r.base_url) && (
              <div className="settings-detail mono">
                {[type === "api-key" ? r.provider : null, r.model, r.base_url].filter(Boolean).join(" · ")}
              </div>
            )}
            {r?.detail && !r.connected && <div className="settings-fail">{r.detail}</div>}
            {type === "oauth-claude" ? (
              oauthPolling ? (
                <div className="settings-note">Waiting for authorization in the browser…</div>
              ) : (
                <button className="btn" onClick={startOAuthFlow}>
                  {isConfigured ? "Sign in again" : "Sign in with Claude"}
                </button>
              )
            ) : (
              open !== type && (
                <div className="settings-actions">
                  {!r?.connected && !isConfigured && (
                    <button className="btn" onClick={() => show(type)}>
                      Connect
                    </button>
                  )}
                  {r?.detail && !r.connected && (
                    <button className="btn" onClick={() => show(type)}>
                      Reconnect
                    </button>
                  )}
                  {r?.connected && !isActive && (
                    <button className="btn" onClick={() => void run(type, () => activateProvider(type))} disabled={busy !== null}>
                      Use
                    </button>
                  )}
                  {isConfigured && (
                    <button
                      className="btn btn-danger"
                      onClick={() => void run(type, () => disconnectProvider(type))}
                      disabled={busy !== null}
                    >
                      Disconnect
                    </button>
                  )}
                </div>
              )
            )}

            {type === "api-key" && open === type && (
              <form className="settings-form" onSubmit={(e) => { e.preventDefault(); submitApiKey(); }}>
                <div className="settings-radios">
                  {API_PROVIDERS.map((p) => (
                    <label key={p.id} className="radio-row">
                      <input
                        type="radio"
                        name="api-provider"
                        checked={apiProvider === p.id}
                        onChange={() => pickApiProvider(p.id)}
                      />
                      {p.label}
                    </label>
                  ))}
                </div>
                <label className="field-block">
                  <span className="field-label">Model</span>
                  <input
                    className="field"
                    placeholder={api.model ? `model, e.g. ${api.model}` : "model, as the endpoint names it"}
                    value={apiModel}
                    onChange={(e) => setApiModel(e.target.value)}
                  />
                </label>
                {apiProvider === "glm" ? (
                  <select
                    className="field"
                    aria-label="GLM endpoint"
                    value={apiBaseUrl}
                    onChange={(e) => setApiBaseUrl(e.target.value)}
                  >
                    {glmEndpoints.map((e) => (
                      <option key={e.url} value={e.url}>
                        {e.label}
                      </option>
                    ))}
                  </select>
                ) : apiProvider === "custom" ? (
                  <label className="field-block">
                    <span className="field-label">Base URL</span>
                    <input
                      className="field"
                      placeholder="base_url (OpenAI-compatible)"
                      value={apiBaseUrl}
                      onChange={(e) => setApiBaseUrl(e.target.value)}
                    />
                  </label>
                ) : null}
                <label className="field-block">
                  <span className="field-label">API key</span>
                  <input
                    className="field"
                    type="password"
                    placeholder="api key"
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                  />
                </label>
                <div className="settings-actions">
                  <button className="btn" type="submit" disabled={busy !== null || !apiKey.trim() || !apiModel.trim()}>
                    {busy === "api-key" ? "Connecting…" : "Connect"}
                  </button>
                  <button className="btn btn-quiet" type="button" onClick={() => setOpen(null)}>
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {type === "local" && open === type && (
              <form className="settings-form" onSubmit={(e) => { e.preventDefault(); submitLocal(); }}>
                <label className="field-block">
                  <span className="field-label">Base URL</span>
                  <input
                    className="field"
                    placeholder="base_url, e.g. http://localhost:11434/v1"
                    value={localBaseUrl}
                    onChange={(e) => setLocalBaseUrl(e.target.value)}
                  />
                </label>
                <label className="field-block">
                  <span className="field-label">Model</span>
                  <input
                    className="field"
                    placeholder="model, e.g. llama3"
                    value={localModel}
                    onChange={(e) => setLocalModel(e.target.value)}
                  />
                </label>
                <div className="settings-actions">
                  <button className="btn" type="submit" disabled={busy !== null || !localModel.trim() || !localBaseUrl.trim()}>
                    {busy === "local" ? "Connecting…" : "Connect"}
                  </button>
                  <button className="btn btn-quiet" type="button" onClick={() => setOpen(null)}>
                    Cancel
                  </button>
                </div>
              </form>
            )}
          </section>
        );
      })}

      <h2 className="settings-heading">Explaining</h2>
      <section className="settings-card">
        <label className="settings-label" htmlFor="explain-style">
          How to explain things to you
        </label>
        <textarea
          id="explain-style"
          className="field settings-textarea"
          rows={4}
          maxLength={600}
          placeholder={EXPLAIN_PLACEHOLDER}
          value={explainStyle}
          onChange={(e) => setExplainStyle(e.target.value)}
        />
        <div className="settings-actions settings-actions-row">
          <button className="btn" onClick={() => void saveExplainStyle()} disabled={savingStyle || !styleDirty}>
            {savingStyle ? "Saving…" : "Save"}
          </button>
          {/* always there, so typing the first change moves nothing below it */}
          <span className={styleDirty ? "settings-state" : "settings-state settings-state-blank"}>
            Not saved yet
          </span>
        </div>
        <p className="settings-note">
          Joins every explanation, visualization and answer. It holds over what a document's own map says
          about you.
        </p>
      </section>

      <h2 className="settings-heading">Reading</h2>
      <section className="settings-card">
        <span className="settings-label">Open documents in</span>
        <div className="settings-radios">
          {PAGE_MODES.map((m) => (
            <label key={m.id} className="radio-row">
              <input
                type="radio"
                name="page-mode"
                checked={prefs?.page_mode === m.id}
                onChange={() => void onPrefs({ page_mode: m.id }).catch(reportError)}
              />
              {m.label}
            </label>
          ))}
        </div>
        <span className="settings-state">
          Applies to documents you open from now on; the bar's page button switches while you read.
        </span>

        <span className="settings-label">Covers in the library</span>
        <div className="settings-radios">
          {COVER_STYLES.map((c) => (
            <label key={c.id} className="radio-row">
              <input
                type="radio"
                name="cover-style"
                checked={prefs?.cover_style === c.id}
                onChange={() => void onPrefs({ cover_style: c.id }).catch(reportError)}
              />
              {c.label}
            </label>
          ))}
        </div>
        <span className="settings-state">
          Page 1 of each paper, or a cover drawn from its title and author.
        </span>

        <span className="settings-label">Colours on the page</span>
        <div className="settings-colours">
          {COLOURS.map(({ key, label }) => (
            <label key={key} className="settings-colour">
              <input
                type="color"
                aria-label={label}
                value={prefs?.[key] ?? DEFAULT_PREFERENCES[key]}
                onChange={(e) => void onPrefs({ [key]: e.target.value } as Partial<Preferences>).catch(reportError)}
              />
              {label}
            </label>
          ))}
          {COLOURS.some(({ key }) => prefs && prefs[key] !== DEFAULT_PREFERENCES[key]) && (
            <button
              className="btn btn-quiet"
              onClick={() =>
                void onPrefs({
                  note_color: DEFAULT_PREFERENCES.note_color,
                  worked_color: DEFAULT_PREFERENCES.worked_color,
                }).catch(reportError)
              }
            >
              Reset colours
            </button>
          )}
        </div>
        <p className="settings-note">
          The first over a passage you kept, the second over a note the agent added to: an answer or a
          connection kept on it.
        </p>

        <label className="settings-check">
          <input
            type="checkbox"
            checked={prefs?.companion ?? false}
            onChange={(e) => void onPrefs({ companion: e.target.checked }).catch(reportError)}
          />
          <span>
            Offer help on the pages a document gets hard
            <span className="settings-note">
              After a few seconds on such a page, one suggestion above this sidebar: explain it, or take up a
              question you left open. Nothing is sent until you press it.
            </span>
          </span>
        </label>
        <label className="settings-row">
          <span>At most one offer</span>
          <select
            className="field"
            value={prefs?.companion_gap ?? 120}
            disabled={!prefs?.companion}
            onChange={(e) => void onPrefs({ companion_gap: Number(e.target.value) as Preferences["companion_gap"] }).catch(reportError)}
          >
            {COMPANION_GAPS.map((g) => (
              <option key={g.seconds} value={g.seconds}>
                {g.label}
              </option>
            ))}
          </select>
        </label>
      </section>

      <h2 className="settings-heading">Research</h2>
      <section className="settings-card">
        <span className="settings-label">Semantic Scholar API key</span>
        <p className="settings-note">
          Finding connections works without one. A key lifts the catalogue's rate limit, so searches are
          retried less. Kept in the OS keychain.
        </p>
        <div className={`settings-detail mono${prefs?.s2_key_set ? "" : " muted"}`}>
          {prefs?.s2_key_set ? "A key is stored." : "No key stored."}
        </div>
        {prefs?.s2_key_set && (
          <button className="btn btn-danger" onClick={() => void removeS2Key()} disabled={busy !== null}>
            Remove key
          </button>
        )}
        <form
          className="settings-form"
          onSubmit={(e) => {
            e.preventDefault();
            void saveS2Key();
          }}
        >
          <label className="field-block">
            <span className="field-label">API key</span>
            <input
              className="field"
              type="password"
              placeholder={prefs?.s2_key_set ? "Replace with another key" : "api key"}
              value={s2KeyInput}
              onChange={(e) => setS2KeyInput(e.target.value)}
            />
          </label>
          <button className="btn" type="submit" disabled={busy !== null || !s2KeyInput.trim()}>
            {busy === "s2" ? "Saving…" : prefs?.s2_key_set ? "Replace key" : "Save key"}
          </button>
        </form>
      </section>
    </div>
  );
}
