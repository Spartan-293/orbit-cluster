"""CLI de Orbit."""

from __future__ import annotations

import json
import time

import click
import httpx

from .config import load_config
from .server import serve as serve_orchestrator
from .worker import main as worker_main

DEFAULT_URL = "http://127.0.0.1:8600"
import os

TOKEN = os.environ.get("ORBIT_TOKEN", "")
HEADERS = {"X-Orbit-Token": TOKEN} if TOKEN else {}


@click.group()
def cli() -> None:
    """Orbit: orquestador de cluster de IA local."""


@cli.command()
@click.option("--config", default=None, help="Ruta a nodes.json")
def serve(config: str | None) -> None:
    """Arranca el orquestador."""
    serve_orchestrator(config)


@cli.command("worker")
@click.option("--node", required=True)
@click.option("--config", default=None)
@click.option("--host", default=None)
@click.option("--port", type=int, default=None)
@click.option("--one-shot", is_flag=True)
def worker_cmd(node: str, config: str | None, host: str | None, port: int | None, one_shot: bool) -> None:
    """Arranca un worker en esta laptop."""
    from . import worker as worker_mod

    worker_mod.run_worker(node, config, host, port, one_shot)


@cli.command()
@click.option("--kind", required=True, type=click.Choice(["code", "textures", "vision", "model3d"]))
@click.option("--prompt", required=True)
@click.option("--node", default=None, help="ID de nodo forzado")
@click.option("--params", default=None, help="JSON con parámetros del backend")
@click.option("--url", default=DEFAULT_URL)
def submit(kind: str, prompt: str, node: str | None, params: str | None, url: str) -> None:
    """Envía una tarea al cluster."""
    payload: dict = {"kind": kind, "prompt": prompt}
    if node:
        payload["node"] = node
    if params:
        payload["params"] = json.loads(params)
    with httpx.Client(timeout=30, headers=HEADERS) as client:
        resp = client.post(f"{url}/tasks", json=payload)
        resp.raise_for_status()
        task = resp.json()
    click.echo(f"Tarea {task['id']} encolada ({kind})")


@cli.command()
@click.option("--url", default=DEFAULT_URL)
@click.option("--status", default=None)
def tasks(url: str, status: str | None) -> None:
    """Lista tareas."""
    params = {"status": status} if status else {}
    with httpx.Client(timeout=30, headers=HEADERS) as client:
        resp = client.get(f"{url}/tasks", params=params)
        resp.raise_for_status()
        data = resp.json()
    for t in data:
        click.echo(f"{t['id']}  {t['status']:8}  {t['kind']:9}  {t.get('node') or '-'}")


@cli.command()
@click.argument("task_id")
@click.option("--url", default=DEFAULT_URL)
@click.option("--wait", is_flag=True, help="Esperar hasta que termine")
@click.option("--timeout", default=1800.0, show_default=True, help="Segundos máximos de espera")
def result(task_id: str, url: str, wait: bool, timeout: float) -> None:
    """Muestra el resultado de una tarea."""
    deadline = time.time() + timeout
    with httpx.Client(timeout=30, headers=HEADERS) as client:
        while True:
            resp = client.get(f"{url}/tasks/{task_id}")
            resp.raise_for_status()
            task = resp.json()
            if not wait or task["status"] in ("done", "failed", "cancelled"):
                break
            if time.time() > deadline:
                click.echo("Timeout esperando la tarea", err=True)
                raise SystemExit(2)
            time.sleep(1)
    click.echo(json.dumps(task, indent=2, ensure_ascii=False))


@cli.command()
@click.argument("task_id")
@click.option("--url", default=DEFAULT_URL)
def cancel(task_id: str, url: str) -> None:
    """Cancela una tarea."""
    with httpx.Client(timeout=30, headers=HEADERS) as client:
        resp = client.post(f"{url}/tasks/{task_id}/cancel", json={})
        resp.raise_for_status()
        click.echo(json.dumps(resp.json(), indent=2, ensure_ascii=False))


@cli.command()
@click.argument("task_id")
@click.option("--url", default=DEFAULT_URL)
def logs(task_id: str, url: str) -> None:
    """Muestra los eventos de una tarea."""
    with httpx.Client(timeout=30, headers=HEADERS) as client:
        resp = client.get(f"{url}/tasks/{task_id}/events")
        resp.raise_for_status()
        for event in resp.json():
            click.echo(f"{event['at']} [{event['level']}] {event['message']}")


@cli.command()
def mcp() -> None:
    """Arranca el servidor MCP (stdio) para OpenCode."""
    from .mcp_server import main as mcp_main

    mcp_main()


@cli.command()
def tui() -> None:
    """Arranca la interfaz terminal interactiva (requiere Bun)."""
    import shutil
    import subprocess
    from pathlib import Path

    tui_dir = Path(__file__).parent.parent / "tui"
    index = tui_dir / "src" / "index.tsx"
    if not index.exists():
        raise SystemExit(f"No se encontró la TUI en {tui_dir}")
    if not shutil.which("bun"):
        raise SystemExit("Bun no está en el PATH. Instálalo desde https://bun.sh")
    subprocess.run(["bun", "run", str(index)], cwd=str(tui_dir), check=True)


@cli.command()
@click.option("--url", default=DEFAULT_URL)
def nodes(url: str) -> None:
    """Lista los nodos del cluster."""
    with httpx.Client(timeout=30, headers=HEADERS) as client:
        resp = client.get(f"{url}/nodes")
        resp.raise_for_status()
        click.echo(json.dumps(resp.json(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    cli()
