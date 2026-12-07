"""Worker HTTP que corre en cada laptop.

Recibe POST /run, ejecuta el backend correspondiente y devuelve el resultado.
El proceso se apaga al terminar si se lanza con --one-shot.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel

from .backends import BackendError
from .config import load_config
from .models import TaskKind, WorkerRequest, WorkerResult

app = FastAPI(title="Orbit Worker")
_config = None
_node_id: str | None = None
_one_shot = False
_should_stop = False


class Health(BaseModel):
    ok: bool
    node: str
    tasks: list[str]


@app.get("/health", response_model=Health)
async def health() -> Health:
    node = _config.find_node(_node_id) if _config and _node_id else {}
    return Health(ok=True, node=_node_id or "?", tasks=node.get("tasks", []))


async def _llama(req: WorkerRequest, spec: dict) -> str:
    """Llama a llama-server con formato OpenAI compatible."""
    model = spec.get("model", "")
    url = spec.get("url", "http://127.0.0.1:8080/v1/chat/completions")
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": req.prompt}],
        "temperature": req.params.get("temperature", 0.2),
        "max_tokens": req.params.get("max_tokens", 1024),
        "stream": False,
    }
    async with httpx.AsyncClient(timeout=spec.get("timeout", 900.0)) as client:
        resp = await client.post(url, json=payload)
        if resp.status_code >= 400:
            raise BackendError(f"llama HTTP {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise BackendError(f"Respuesta llama inesperada: {str(data)[:300]}") from exc


async def _comfy(req: WorkerRequest, spec: dict) -> str:
    """Envía un workflow simple a ComfyUI y devuelve la ruta del archivo."""
    url = spec.get("url", "http://127.0.0.1:8188").rstrip("/")
    workflow = req.params.get("workflow")
    if workflow is None:
        raise BackendError("textures requiere params.workflow (JSON de ComfyUI)")
    async with httpx.AsyncClient(timeout=spec.get("timeout", 900.0)) as client:
        resp = await client.post(f"{url}/prompt", json={"prompt": workflow})
        if resp.status_code >= 400:
            raise BackendError(f"ComfyUI HTTP {resp.status_code}: {resp.text[:500]}")
        return json.dumps(resp.json())


async def _tripo(req: WorkerRequest, spec: dict) -> str:
    url = spec.get("url", "http://127.0.0.1:8190").rstrip("/")
    payload = {"prompt": req.prompt, **req.params}
    async with httpx.AsyncClient(timeout=spec.get("timeout", 1800.0)) as client:
        resp = await client.post(f"{url}/generate", json=payload)
        if resp.status_code >= 400:
            raise BackendError(f"3D HTTP {resp.status_code}: {resp.text[:500]}")
        return resp.text[:2000]


async def _command(req: WorkerRequest, spec: dict) -> str:
    """Backend genérico: ejecuta un comando con la tarea por stdin."""
    cmd = spec.get("command")
    if not cmd:
        raise BackendError("backend command sin comando")
    proc = await asyncio.create_subprocess_shell(
        cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate((req.prompt + "\n").encode())
    if proc.returncode != 0:
        raise BackendError(err.decode(errors="replace")[:1000])
    return out.decode(errors="replace")[:10000]


async def _execute(req: WorkerRequest) -> str:
    node = _config.find_node(_node_id) if _config else None
    if not node:
        raise BackendError(f"Nodo {_node_id} no encontrado en nodes.json")
    spec = node.get("backends", {}).get(req.kind.value)
    if not spec:
        raise BackendError(f"Nodo {_node_id} no soporta {req.kind.value}")
    kind = spec.get("kind", "llama")
    if kind in ("llama", "ollama"):
        return await _llama(req, spec)
    if kind == "comfy":
        return await _comfy(req, spec)
    if kind == "tripo":
        return await _tripo(req, spec)
    if kind == "command":
        return await _command(req, spec)
    raise BackendError(f"Backend desconocido: {kind}")


@app.post("/run", response_model=WorkerResult)
async def run(req: WorkerRequest) -> WorkerResult:
    global _should_stop
    try:
        result = await _execute(req)
        return WorkerResult(task_id=req.task_id, ok=True, result=result)
    except Exception as exc:
        return WorkerResult(task_id=req.task_id, ok=False, error=str(exc))
    finally:
        if _one_shot:
            _should_stop = True


async def _stop_later() -> None:
    while not _should_stop:
        await asyncio.sleep(0.2)
    await asyncio.sleep(0.3)
    os._exit(0)


def main() -> None:
    global _config, _node_id, _one_shot
    parser = argparse.ArgumentParser(description="Orbit Worker")
    parser.add_argument("--node", required=True, help="ID del nodo en nodes.json")
    parser.add_argument("--config", default=None, help="Ruta a nodes.json")
    parser.add_argument("--host", default=None, help="IP de escucha (default: la del nodo)")
    parser.add_argument("--port", type=int, default=None, help="Puerto (default: el del nodo)")
    parser.add_argument("--one-shot", action="store_true", help="Apagar tras una tarea")
    args = parser.parse_args()

    _config = load_config(args.config)
    _node_id = args.node
    _one_shot = args.one_shot
    node = _config.find_node(args.node)
    if not node:
        print(f"Nodo {args.node} no encontrado", file=sys.stderr)
        sys.exit(2)

    host = args.host or node.get("host", "127.0.0.1")
    port = args.port or int(node.get("port", 8611))
    if host not in ("0.0.0.0", "127.0.0.1", "localhost"):
        print("AVISO: escuchar en una IP LAN requiere red de confianza", file=sys.stderr)

    if _one_shot:
        asyncio.get_event_loop().create_task(_stop_later())
    print(f"[Orbit Worker] {args.node} en {host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="warning")


def run_worker(
    node: str,
    config: str | None = None,
    host: str | None = None,
    port: int | None = None,
    one_shot: bool = False,
) -> None:
    """Arranca un worker con parámetros ya resueltos (lo usa el CLI)."""
    global _config, _node_id, _one_shot
    _config = load_config(config)
    _node_id = node
    _one_shot = one_shot
    target = _config.find_node(node)
    if not target:
        raise SystemExit(f"Nodo {node} no encontrado en nodes.json")
    listen_host = host or target.get("host", "127.0.0.1")
    listen_port = port or int(target.get("port", 8611))
    if one_shot:
        asyncio.get_event_loop().create_task(_stop_later())
    print(f"[Orbit Worker] {node} en {listen_host}:{listen_port}")
    uvicorn.run(app, host=listen_host, port=listen_port, log_level="warning")


if __name__ == "__main__":
    main()
