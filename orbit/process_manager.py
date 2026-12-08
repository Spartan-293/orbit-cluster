"""Gestión del ciclo de vida de los backends de IA.

Cada tarea puede declarar un backend con un comando de arranque. El ProcessManager
lo levanta antes de ejecutar la tarea y lo apaga al terminar, para no dejar
procesos de inferencia consumiendo RAM.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shlex
import signal
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("orbit.process")


@dataclass
class ManagedProcess:
    name: str
    proc: asyncio.subprocess.Process | None = None
    ready: bool = False


class ProcessManager:
    """Arranca y detiene procesos de backend por nodo."""

    def __init__(self, timeout_ready: float = 120.0) -> None:
        self.timeout_ready = timeout_ready
        self._processes: dict[str, ManagedProcess] = {}

    async def start(self, name: str, spec: dict[str, Any]) -> ManagedProcess:
        cmd = spec.get("command")
        if not cmd:
            return ManagedProcess(name=name, ready=True)

        entry = self._processes.get(name)
        if entry and entry.proc and entry.proc.returncode is None:
            return entry

        log.info("Levantando backend %s: %s", name, cmd)
        proc = await asyncio.create_subprocess_exec(
            *shlex.split(cmd),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            env={**os.environ, **spec.get("env", {})},
        )
        entry = ManagedProcess(name=name, proc=proc, ready=False)
        self._processes[name] = entry

        # Si el backend expone /health, esperamos a que esté listo.
        url = spec.get("health_url")
        if url:
            import httpx

            deadline = asyncio.get_event_loop().time() + self.timeout_ready
            while asyncio.get_event_loop().time() < deadline:
                if proc.returncode is not None:
                    err = await proc.stderr.read() if proc.stderr else b""
                    raise RuntimeError(f"Backend {name} murió: {err.decode(errors='replace')[:500]}")
                try:
                    async with httpx.AsyncClient(timeout=1.0) as client:
                        resp = await client.get(url)
                        if resp.status_code < 400:
                            entry.ready = True
                            break
                except Exception:
                    pass
                await asyncio.sleep(0.5)
            else:
                raise TimeoutError(f"Backend {name} no estuvo listo en {self.timeout_ready}s")
        else:
            entry.ready = True
        return entry

    async def stop(self, name: str) -> None:
        entry = self._processes.get(name)
        if not entry or not entry.proc or entry.proc.returncode is not None:
            return
        log.info("Apagando backend %s", name)
        try:
            os.killpg(os.getpgid(entry.proc.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            try:
                entry.proc.terminate()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(entry.proc.wait(), timeout=10)
        except asyncio.TimeoutError:
            try:
                os.killpg(os.getpgid(entry.proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        entry.ready = False

    async def stop_all(self) -> None:
        for name in list(self._processes):
            await self.stop(name)


_manager = ProcessManager()


def get_manager() -> ProcessManager:
    return _manager
