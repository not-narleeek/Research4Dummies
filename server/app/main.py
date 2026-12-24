"""Research4Dummies local server.

P0/P1: health, the library and its files, reader state, provider management and the
agent chat SSE endpoint. Ingestion and artifact services arrive in later phases (see PLAN.md).
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .routers import agent, books, catalog, fs, memory, preferences, providers, reader, research

app = FastAPI(title="Research4Dummies", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": "research4dummies"}


app.include_router(books.router)
app.include_router(catalog.router)
app.include_router(preferences.router)
app.include_router(reader.router)
app.include_router(providers.router)
app.include_router(agent.router)
app.include_router(memory.router)
app.include_router(fs.router)
app.include_router(research.router)
