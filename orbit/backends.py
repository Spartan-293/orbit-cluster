"""Adaptadores de backend: convierten una tarea en una petición HTTP al worker."""

from __future__ import annotations

from typing import Any

import httpx

from .models import Task


class BackendError(RuntimeError):
    pass


async def _post_json(url: str, payload: dict, *, timeout: float = 600.0) -> dict:
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, json=payload)
        if response.status_code >= 400:
            raise BackendError(f"HTTP {response.status_code}: {response.text[:500]}")
        return response.json()


async def dispatch(task: Task, node: dict[str, Any]) -> str:
    """Envía la tarea al worker y devuelve el texto/resultado."""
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
    return str(data.get("result", ""))
