"""Adaptadores de backend: ejecutan tareas en el worker y devuelven texto + archivos."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import httpx

from .models import Task, WorkerResult

BACKENDS_DIR = Path(__file__).parent / "backends"
BACKENDS_DIR.mkdir(exist_ok=True)


class BackendError(RuntimeError):
    pass


def _file_artifact(path: str | Path, mime: str = "application/octet-stream") -> dict:
    p = Path(path)
    return {
        "name": p.name,
        "data_base64": base64.b64encode(p.read_bytes()).decode(),
        "mime": mime,
    }


async def _post_json(url: str, payload: dict, *, timeout: float = 1800.0) -> dict:
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, json=payload)
        if response.status_code >= 400:
            raise BackendError(f"HTTP {response.status_code}: {response.text[:500]}")
        return response.json()


async def dispatch(task: Task, node: dict[str, Any]) -> WorkerResult:
    """Envía la tarea al worker y devuelve texto y artefactos."""
    base = f"http://{node['host']}:{node['port']}".rstrip("/")
    payload = {
        "task_id": task.id,
        "kind": task.kind.value,
        "prompt": task.prompt,
        "params": task.params,
    }
    data = await _post_json(f"{base}/run", payload)
    if not data.get("ok", False):
        raise BackendError(str(data.get("error", "error desconocido")))
    return WorkerResult(
        task_id=task.id,
        ok=True,
        result=str(data.get("result", "")),
        artifacts=list(data.get("artifacts", []) or []),
        error=str(data.get("error", "")),
    )


# Funciones auxiliares usadas por el worker.
def file_artifact(path: str | Path, mime: str = "application/octet-stream") -> dict:
    return _file_artifact(path, mime)
