"""Orquestador Orbit: API HTTP + bucle de despacho con reintentos."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .backends import BackendError, dispatch
from .config import Config, load_config
from .db import TaskDB
from .models import Task, TaskCreate, TaskStatus

_cfg: Config
_db: TaskDB
_dispatcher_task: asyncio.Task | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _dispatcher_task
    _dispatcher_task = asyncio.create_task(_dispatch_loop())
    yield
    if _dispatcher_task:
        _dispatcher_task.cancel()


app = FastAPI(title="Orbit Orchestrator", lifespan=lifespan)


class TaskOut(BaseModel):
    id: str
    status: str
    kind: str
    node: str | None = None
    result: str | None = None
    error: str | None = None


class EventOut(BaseModel):
    level: str
    message: str
    at: str


def setup(config_path: str | None = None) -> None:
    global _cfg, _db
    _cfg = load_config(config_path)
    _db = TaskDB(str(Path(_cfg.orch.get("db_path", "orbit.db"))))


def pick_node(kind: str, preferred: str | None = None) -> dict[str, Any] | None:
    if preferred:
        node = _cfg.find_node(preferred)
        if node and kind in node.get("tasks", []):
            return node
        return None
    nodes = _cfg.nodes_for(kind)
    return nodes[0] if nodes else None


async def _probe(node: dict[str, Any]) -> bool:
    url = f"http://{node['host']}:{node['port']}/health"
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(url)
            return resp.status_code == 200
    except Exception:
        return False


async def _dispatch_loop() -> None:
    interval = float(_cfg.orch.get("poll_seconds", 1.0))
    max_retries = int(_cfg.orch.get("max_retries", 3))
    results_dir = Path(_cfg.orch.get("results_dir", "results"))
    results_dir.mkdir(parents=True, exist_ok=True)

    while True:
        try:
            task = _db.next_queued()
            if task:
                node = pick_node(task.kind.value, task.node)
                if not node:
                    _db.mark_failed(task.id, f"Sin nodo para {task.kind.value}", False)
                else:
                    # Contar el intento aunque el worker esté caído para no repetir eternamente.
                    _db.mark_running(task.id, node["id"])
                    current = _db.get(task.id)
                    attempts = current.attempts if current else task.attempts + 1
                    if not await _probe(node):
                        _db.log(task.id, "WARN", f"Nodo {node['id']} no responde")
                        _db.mark_failed(
                            task.id, f"Worker {node['id']} caído", attempts < max_retries
                        )
                    else:
                        try:
                            result = await dispatch(task, node)
                            out = results_dir / f"{task.id}.txt"
                            out.write_text(result, encoding="utf-8")
                            _db.mark_done(task.id, str(out))
                            _db.log(task.id, "INFO", f"Resultado guardado en {out}")
                        except Exception as exc:
                            _db.mark_failed(task.id, str(exc), attempts < max_retries)
        except Exception as exc:
            print(f"[Orbit] Error en dispatcher: {exc}")
        await asyncio.sleep(interval)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True, "nodes": len(_cfg.nodes), "tasks": len(_db.list())}


@app.post("/tasks", response_model=TaskOut)
async def submit(create: TaskCreate) -> TaskOut:
    import uuid

    task = _db.add(create, uuid.uuid4().hex[:12])
    return TaskOut(**task.model_dump())


@app.get("/tasks", response_model=list[TaskOut])
async def list_tasks(limit: int = 50, status: str | None = None) -> list[TaskOut]:
    return [TaskOut(**t.model_dump()) for t in _db.list(limit, status)]


@app.get("/tasks/{task_id}", response_model=TaskOut)
async def get_task(task_id: str) -> TaskOut:
    task = _db.get(task_id)
    if not task:
        raise HTTPException(404, "Tarea no encontrada")
    return TaskOut(**task.model_dump())


@app.get("/tasks/{task_id}/events", response_model=list[EventOut])
async def get_events(task_id: str) -> list[EventOut]:
    return [EventOut(**e) for e in _db.events(task_id)]


@app.get("/nodes")
async def get_nodes() -> list[dict[str, Any]]:
    return [
        {
            "id": n["id"],
            "host": n["host"],
            "port": n["port"],
            "tasks": n.get("tasks", []),
        }
        for n in _cfg.nodes
    ]


def serve(config_path: str | None = None) -> None:
    import os

    setup(config_path or os.environ.get("ORBIT_CONFIG"))
    uvicorn.run(
        app,
        host=str(_cfg.orch.get("host", "0.0.0.0")),
        port=int(_cfg.orch.get("port", 8600)),
        log_level="warning",
    )


if __name__ == "__main__":
    serve()
