"""Orquestador Orbit: API HTTP + dispatcher concurrente con reintentos."""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Header, Depends
from pydantic import BaseModel

from .artifacts import save_payload
from .backends import BackendError, dispatch
from .config import Config, load_config
from .db import TaskDB
from .models import Task, TaskCreate, WorkerResult

_cfg: Config
_db: TaskDB
_dispatcher_task: asyncio.Task | None = None
_sem: asyncio.Semaphore
_inflight: dict[str, str] = {}
_running: dict[str, asyncio.Task] = {}
_cancelled: set[str] = set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _dispatcher_task, _sem
    _sem = asyncio.Semaphore(max(1, int(_cfg.orch.get("max_concurrent", 3))))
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
    attempts: int = 0


class EventOut(BaseModel):
    level: str
    message: str
    at: str


async def verify_token(x_orbit_token: str | None = Header(default=None)) -> None:
    """Token opcional: si está configurado, todas las peticiones lo requieren."""
    expected = _cfg.orch.get("token")
    if expected and x_orbit_token != expected:
        raise HTTPException(401, "Token inválido")


def setup(config_path: str | None = None) -> None:
    global _cfg, _db
    _cfg = load_config(config_path)
    _db = TaskDB(str(_cfg.orch.get("db_path", os.environ.get("ORBIT_DB", "orbit.db"))))


def pick_node(kind: str, preferred: str | None = None) -> dict[str, Any] | None:
    if preferred:
        node = _cfg.find_node(preferred)
        if node and kind in node.get("tasks", []) and preferred not in _inflight.values():
            return node
        return None
    libres = [
        n for n in _cfg.nodes_for(kind)
        if n["id"] not in _inflight.values()
    ]
    return libres[0] if libres else None


async def _probe(node: dict[str, Any], kind: str | None = None) -> bool:
    """Comprueba el worker y, si el backend expone health_url, también el backend."""
    url = f"http://{node['host']}:{node['port']}/health"
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return False
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    except Exception:
        return False

    if kind and data.get("backends_ready") is False:
        return False
    return True


async def _backend_ready(node: dict[str, Any], kind: str) -> bool:
    """Sondeo del backend real (llama/ComfyUI/3D) antes de despachar."""
    spec = node.get("backends", {}).get(kind, {})
    url = spec.get("health_url")
    if not url:
        return True
    if "{host}" in url:
        url = url.replace("{host}", str(node["host"]))
    try:
        async with httpx.AsyncClient(timeout=float(spec.get("health_timeout", 3.0))) as client:
            resp = await client.get(url)
            return resp.status_code < 400
    except Exception:
        return False


async def _run_task(task: Task, node: dict[str, Any], max_retries: int,
                    results_dir: Path) -> None:
    async with _sem:
        _inflight[task.id] = node["id"]
        _db.mark_running(task.id, node["id"])
        current = _db.get(task.id)
        attempts = current.attempts if current else task.attempts + 1
        timeout = float(node.get("timeout", _cfg.orch.get("task_timeout", 1800)))
        try:
            if not await _probe(node, task.kind.value):
                raise RuntimeError(f"Worker {node['id']} caído")
            if not await _backend_ready(node, task.kind.value):
                raise RuntimeError(f"Backend {task.kind.value} no responde en {node['id']}")
            if task.id in _cancelled:
                _cancelled.discard(task.id)
                raise asyncio.CancelledError()
            result: WorkerResult = await asyncio.wait_for(
                dispatch(task, node, token=_cfg.orch.get("token")), timeout=timeout
            )
            payload = {
                "ok": result.ok,
                "text": result.result,
                "artifacts": result.artifacts,
                "error": result.error,
            }
            index = save_payload(results_dir, task.id, _artifact_payload(payload))
            _db.mark_done(task.id, str(results_dir / task.id / "index.json"))
            _db.log(task.id, "INFO", f"Resultado guardado ({len(result.artifacts)} archivos)")
        except asyncio.CancelledError:
            _db.mark_failed(task.id, "Cancelada por el usuario", False)
            _db.log(task.id, "WARN", "Tarea cancelada")
            raise
        except asyncio.TimeoutError:
            _db.mark_failed(task.id, f"Timeout tras {timeout:.0f}s", attempts < max_retries)
            if attempts < max_retries:
                backoff = min(2 ** (attempts - 1), 30)
                _db.log(task.id, "INFO", f"Reintento en {backoff}s")
                await asyncio.sleep(backoff)
        except Exception as exc:
            _db.mark_failed(task.id, str(exc), attempts < max_retries)
            if attempts < max_retries:
                backoff = min(2 ** (attempts - 1), 30)
                _db.log(task.id, "INFO", f"Reintento en {backoff}s")
                await asyncio.sleep(backoff)
        finally:
            _inflight.pop(task.id, None)
            _running.pop(task.id, None)


def _artifact_payload(payload: dict[str, Any]):
    from .artifacts import Artifact, WorkerPayload

    return WorkerPayload(
        ok=payload["ok"],
        text=payload["text"],
        artifacts=[Artifact(**a) for a in payload["artifacts"]],
        error=payload["error"],
    )


async def _dispatch_loop() -> None:
    interval = float(_cfg.orch.get("poll_seconds", 0.5))
    max_retries = int(_cfg.orch.get("max_retries", 3))
    results_dir = Path(_cfg.orch.get("results_dir", os.environ.get("ORBIT_RESULTS_DIR", "results")))
    results_dir.mkdir(parents=True, exist_ok=True)

    while True:
        try:
            task = _db.next_queued()
            if task:
                node = pick_node(task.kind.value, task.node)
                if not node:
                    _db.release_to_queued(task.id)
                    _db.log(task.id, "INFO", "Esperando nodo libre")
                else:
                    running = asyncio.create_task(_run_task(task, node, max_retries, results_dir))
                    _running[task.id] = running
        except Exception as exc:
            print(f"[Orbit] Error en dispatcher: {exc}", flush=True)
        await asyncio.sleep(interval)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True, "nodes": len(_cfg.nodes), "inflight": len(_inflight)}


@app.post("/tasks", response_model=TaskOut, dependencies=[Depends(verify_token)])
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


@app.post("/tasks/{task_id}/cancel", dependencies=[Depends(verify_token)])
async def cancel_task(task_id: str) -> dict[str, Any]:
    """Cancela una tarea en cola o en ejecución."""
    task = _db.get(task_id)
    if not task:
        raise HTTPException(404, "Tarea no encontrada")
    if task.status in ("done", "failed"):
        return {"ok": False, "status": task.status, "message": "Ya terminó"}
    running = _running.get(task_id)
    if running and not running.done():
        _cancelled.add(task_id)
        running.cancel()
    else:
        _db.release_to_queued(task_id)
        _db.mark_failed(task_id, "Cancelada por el usuario", False)
    return {"ok": True, "status": "cancelled"}


@app.get("/tasks/{task_id}/result")
async def get_result(task_id: str) -> dict[str, Any]:
    task = _db.get(task_id)
    if not task:
        raise HTTPException(404, "Tarea no encontrada")
    path = Path(task.result) if task.result else None
    if path and path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"status": task.status, "error": task.error}


@app.get("/nodes")
async def get_nodes() -> list[dict[str, Any]]:
    return [
        {
            "id": n["id"], "host": n["host"], "port": n["port"],
            "tasks": n.get("tasks", []),
            "busy": n["id"] in _inflight.values(),
        }
        for n in _cfg.nodes
    ]


def serve(config_path: str | None = None) -> None:
    setup(config_path or os.environ.get("ORBIT_CONFIG"))
    uvicorn.run(
        app,
        host=str(_cfg.orch.get("host", "0.0.0.0")),
        port=int(_cfg.orch.get("port", 8600)),
        log_level="warning",
    )


if __name__ == "__main__":
    serve()
