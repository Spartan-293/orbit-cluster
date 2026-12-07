"""Servidor MCP de Orbit.

Expone el cluster como herramientas para OpenCode u otros clientes MCP.
Transporte: stdio (por defecto). Se conecta a la API HTTP del orquestador.
"""

from __future__ import annotations

import os

import httpx
from mcp.server import MCPServer

mcp = MCPServer("Orbit Cluster")

URL = os.environ.get("ORBIT_URL", "http://127.0.0.1:8600")
TIMEOUT = float(os.environ.get("ORBIT_TIMEOUT", "30"))


def _get(path: str, params: dict | None = None) -> object:
    with httpx.Client(base_url=URL, timeout=TIMEOUT) as client:
        resp = client.get(path, params=params or {})
        resp.raise_for_status()
        return resp.json()


def _post(path: str, payload: dict) -> object:
    with httpx.Client(base_url=URL, timeout=TIMEOUT) as client:
        resp = client.post(path, json=payload)
        resp.raise_for_status()
        return resp.json()


@mcp.tool()
def orbit_submit(kind: str, prompt: str, node: str | None = None) -> str:
    """Envía una tarea al cluster de IA. kind: code, textures, vision o model3d."""
    payload: dict = {"kind": kind, "prompt": prompt}
    if node:
        payload["node"] = node
    task = _post("/tasks", payload)
    return f"Tarea {task['id']} encolada ({task['kind']})"


@mcp.tool()
def orbit_task(task_id: str) -> str:
    """Consulta el estado de una tarea por su ID."""
    import json

    return json.dumps(_get(f"/tasks/{task_id}"), ensure_ascii=False, indent=2)


@mcp.tool()
def orbit_tasks(limit: int = 20, status: str | None = None) -> str:
    """Lista las tareas recientes. status opcional: queued, running, done, failed."""
    import json

    params = {"limit": limit}
    if status:
        params["status"] = status
    return json.dumps(_get("/tasks", params), ensure_ascii=False, indent=2)


@mcp.tool()
def orbit_result(task_id: str) -> str:
    """Devuelve el resultado de una tarea terminada."""
    import json

    task = _get(f"/tasks/{task_id}")
    if not isinstance(task, dict):
        return str(task)
    if task.get("status") != "done":
        return f"Tarea en estado {task.get('status')}: {task.get('error') or 'pendiente'}"
    path = task.get("result")
    if path and os.path.isfile(str(path)):
        return open(str(path), encoding="utf-8").read()
    return json.dumps(task, ensure_ascii=False, indent=2)


@mcp.tool()
def orbit_logs(task_id: str) -> str:
    """Muestra los eventos (logs) de una tarea."""
    import json

    events = _get(f"/tasks/{task_id}/events")
    return json.dumps(events, ensure_ascii=False, indent=2)


@mcp.tool()
def orbit_nodes() -> str:
    """Lista los nodos del cluster y sus capacidades."""
    import json

    return json.dumps(_get("/nodes"), ensure_ascii=False, indent=2)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
