"""Worker HTTP que corre en cada laptop.

Recibe POST /run, levanta el backend si hace falta, ejecuta la tarea, devuelve
texto y archivos, y (si --one-shot) se apaga de forma graceful.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, Header, HTTPException, Depends
from pydantic import BaseModel

from .config import load_config
from .models import WorkerResult, WorkerRequest
from .process_manager import get_manager
from .artifacts import Artifact

app = FastAPI(title="Orbit Worker")
_config = None
_node_id: str | None = None
_one_shot = False
_server: uvicorn.Server | None = None


class Health(BaseModel):
    ok: bool
    node: str
    tasks: list[str]
    backends_ready: bool = True


@app.get("/health", response_model=Health)
async def health() -> Health:
    node = _config.find_node(_node_id) if _config and _node_id else {}
    m = get_manager()
    ready = all(not e.ready or (e.proc and e.proc.returncode is None)
                for e in m._processes.values())
    return Health(ok=True, node=_node_id or "?", tasks=node.get("tasks", []),
                  backends_ready=ready)


async def _http_json(url: str, payload: dict, timeout: float) -> dict:
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:500]}")
        return resp.json()


async def _llama(req: WorkerRequest, spec: dict) -> str:
    model = spec.get("model", "")
    url = spec.get("url", "http://127.0.0.1:8080/v1/chat/completions")
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": req.prompt}],
        "temperature": req.params.get("temperature", 0.2),
        "max_tokens": req.params.get("max_tokens", 1024),
        "stream": False,
    }
    data = await _http_json(url, payload, spec.get("timeout", 900.0))
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Respuesta llama inesperada: {str(data)[:300]}") from exc


async def _ollama(req: WorkerRequest, spec: dict) -> str:
    url = spec.get("url", "http://127.0.0.1:11434/api/generate").rstrip("/")
    payload = {"model": spec.get("model", ""), "prompt": req.prompt, "stream": False}
    data = await _http_json(url, payload, spec.get("timeout", 900.0))
    return str(data.get("response", ""))


async def _comfy(req: WorkerRequest, spec: dict) -> tuple[str, list[Artifact]]:
    url = spec.get("url", "http://127.0.0.1:8188").rstrip("/")
    workflow = req.params.get("workflow")
    if workflow is None:
        raise RuntimeError("textures requiere params.workflow (JSON de ComfyUI)")
    data = await _http_json(f"{url}/prompt", {"prompt": workflow}, spec.get("timeout", 1800.0))
    return json.dumps(data), []


async def _tripo(req: WorkerRequest, spec: dict) -> tuple[str, list[Artifact]]:
    url = spec.get("url", "http://127.0.0.1:8190").rstrip("/")
    payload = {"prompt": req.prompt, **req.params}
    data = await _http_json(f"{url}/generate", payload, spec.get("timeout", 1800.0))
    artifacts: list[Artifact] = []
    model_b64 = data.get("model_base64") or data.get("file_base64")
    if model_b64:
        artifacts.append(
            Artifact(
                name=data.get("filename", "model.glb"),
                data_base64=model_b64,
                mime="model/gltf-binary",
            )
        )
    return str(data.get("text", "")), artifacts


async def _command(req: WorkerRequest, spec: dict) -> tuple[str, list[Artifact]]:
    cmd = spec.get("command")
    if not cmd:
        raise RuntimeError("backend command sin comando")
    proc = await asyncio.create_subprocess_shell(
        cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate((req.prompt + "\n").encode())
    if proc.returncode != 0:
        raise RuntimeError(err.decode(errors="replace")[:1000])
    text = out.decode(errors="replace")[:20000]

    artifacts: list[Artifact] = []
    for pattern in spec.get("artifacts", []):
        for path in Path().glob(pattern):
            if path.is_file():
                artifacts.append(
                    Artifact(
                        name=path.name,
                        data_base64=base64.b64encode(path.read_bytes()).decode(),
                        mime="application/octet-stream",
                    )
                )
    return text, artifacts


async def _execute(req: WorkerRequest) -> tuple[str, list[Artifact]]:
    node = _config.find_node(_node_id) if _config else None
    if not node:
        raise RuntimeError(f"Nodo {_node_id} no encontrado en nodes.json")
    spec = node.get("backends", {}).get(req.kind.value)
    if not spec:
        raise RuntimeError(f"Nodo {_node_id} no soporta {req.kind.value}")

    manager = get_manager()
    await manager.start(req.kind.value, spec)
    try:
        kind = spec.get("kind", "llama")
        if kind == "llama":
            return await _llama(req, spec), []
        if kind == "ollama":
            return await _ollama(req, spec), []
        if kind in ("comfy", "comfyui"):
            return await _comfy(req, spec)
        if kind == "tripo":
            return await _tripo(req, spec)
        if kind == "command":
            return await _command(req, spec)
        raise RuntimeError(f"Backend desconocido: {kind}")
    finally:
        if spec.get("stop_after", True):
            await manager.stop(req.kind.value)


async def verify_token(x_orbit_token: str | None = Header(default=None)) -> None:
    expected = _config.orch.get("token") if _config else None
    if expected and x_orbit_token != expected:
        raise HTTPException(401, "Token inválido")


@app.post("/run", response_model=WorkerResult, dependencies=[Depends(verify_token)])
async def run(req: WorkerRequest) -> WorkerResult:
    global _one_shot
    try:
        result, artifacts = await _execute(req)
        return WorkerResult(
            task_id=req.task_id, ok=True, result=result,
            artifacts=[a.model_dump() for a in artifacts],
        )
    except Exception as exc:
        return WorkerResult(task_id=req.task_id, ok=False, error=str(exc))
    finally:
        if _one_shot and _server is not None:
            _server.should_exit = True


def _start_server(node: str, config: str | None, host: str | None, port: int | None,
                  one_shot: bool) -> None:
    global _config, _node_id, _one_shot, _server
    _config = load_config(config or os.environ.get("ORBIT_CONFIG"))
    _node_id = node
    _one_shot = one_shot
    target = _config.find_node(node)
    if not target:
        raise SystemExit(f"Nodo {node} no encontrado en nodes.json")
    listen_host = host or target.get("host", "127.0.0.1")
    listen_port = port or int(target.get("port", 8611))
    cfg = uvicorn.Config(app, host=listen_host, port=listen_port, log_level="warning")
    _server = uvicorn.Server(cfg)
    print(f"[Orbit Worker] {node} en {listen_host}:{listen_port}", flush=True)
    _server.run()


def main() -> None:
    parser = argparse.ArgumentParser(description="Orbit Worker")
    parser.add_argument("--node", required=True)
    parser.add_argument("--config", default=None)
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--one-shot", action="store_true")
    args = parser.parse_args()
    _start_server(args.node, args.config, args.host, args.port, args.one_shot)


def run_worker(node: str, config: str | None = None, host: str | None = None,
               port: int | None = None, one_shot: bool = False) -> None:
    _start_server(node, config, host, port, one_shot)


if __name__ == "__main__":
    main()
