"""Servidor MCP de Orbit (async, no bloquea el event loop).

Expone el cluster como herramientas para OpenCode u otros clientes MCP.
Transporte: stdio. Se conecta a la API HTTP del orquestador.
"""

from __future__ import annotations

import json
import os

import httpx
from mcp.server import MCPServer

mcp = MCPServer("Orbit Cluster")

URL = os.environ.get("ORBIT_URL", "http://127.0.0.1:8600")
TIMEOUT = float(os.environ.get("ORBIT_TIMEOUT", "30"))
TOKEN = os.environ.get("ORBIT_TOKEN", "")
HEADERS = {"X-Orbit-Token": TOKEN} if TOKEN else {}


async def _get(path: str, params: dict | None = None) -> object:
    async with httpx.AsyncClient(base_url=URL, timeout=TIMEOUT, headers=HEADERS) as client:
        resp = await client.get(path, params=params or {})
        resp.raise_for_status()
        return resp.json()


async def _post(path: str, payload: dict) -> object:
    async with httpx.AsyncClient(base_url=URL, timeout=TIMEOUT, headers=HEADERS) as client:
        resp = await client.post(path, json=payload)
        resp.raise_for_status()
        return resp.json()


@mcp.tool()
async def orbit_submit(kind: str, prompt: str, node: str | None = None,
                       params_json: str | None = None) -> str:
    """Envía una tarea al cluster. kind: code, textures, vision o model3d.
    params_json es un JSON opcional con parámetros del backend."""
    payload: dict = {"kind": kind, "prompt": prompt}
    if node:
        payload["node"] = node
    if params_json:
        payload["params"] = json.loads(params_json)
    task = await _post("/tasks", payload)
    return f"Tarea {task['id']} encolada ({task['kind']})"


@mcp.tool()
async def orbit_task(task_id: str) -> str:
    """Consulta el estado de una tarea por su ID."""
    return json.dumps(await _get(f"/tasks/{task_id}"), ensure_ascii=False, indent=2)


@mcp.tool()
async def orbit_tasks(limit: int = 20, status: str | None = None) -> str:
    """Lista tareas recientes. status opcional: queued, running, done, failed."""
    params = {"limit": limit}
    if status:
        params["status"] = status
    return json.dumps(await _get("/tasks", params), ensure_ascii=False, indent=2)


@mcp.tool()
async def orbit_result(task_id: str) -> str:
    """Devuelve el resultado de una tarea terminada (texto y archivos)."""
    payload = await _get(f"/tasks/{task_id}/result")
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
async def orbit_logs(task_id: str) -> str:
    """Muestra los eventos (logs) de una tarea."""
    return json.dumps(await _get(f"/tasks/{task_id}/events"), ensure_ascii=False, indent=2)


@mcp.tool()
async def orbit_nodes() -> str:
    """Lista los nodos del cluster y su disponibilidad."""
    return json.dumps(await _get("/nodes"), ensure_ascii=False, indent=2)


@mcp.tool()
async def orbit_cancel(task_id: str) -> str:
    """Cancela una tarea en cola o en ejecución."""
    result = await _post(f"/tasks/{task_id}/cancel", {})
    return json.dumps(result, ensure_ascii=False)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
