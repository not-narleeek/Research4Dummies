"""Research4Dummies local server.

P0 skeleton: health endpoint only. AgentRuntime, library, ingestion and
artifact services are added in their own phases (see PLAN.md).
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .routers import agent, books, providers, reader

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
app.include_router(reader.router)
app.include_router(providers.router)
app.include_router(agent.router)
