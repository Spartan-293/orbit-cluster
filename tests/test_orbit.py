"""Tests de Orbit: DB, cola, reintentos, artefactos y servidor."""

from __future__ import annotations

import asyncio
import base64
import os
import tempfile
from pathlib import Path

from orbit.artifacts import Artifact, WorkerPayload, save_payload
from orbit.db import TaskDB
from orbit.models import TaskCreate, TaskStatus

passed = 0
failed = 0


def check(name: str, condition: bool) -> None:
    global passed, failed
    if condition:
        passed += 1
        print(f"OK   {name}")
    else:
        failed += 1
        print(f"FAIL {name}")


def test_db() -> None:
    with tempfile.TemporaryDirectory() as d:
        db = TaskDB(str(Path(d) / "t.db"))
        t = db.add(TaskCreate(kind="code", prompt="hola"), "abc123")
        check("crear tarea", t.status == TaskStatus.QUEUED)
        check("listar tarea", len(db.list()) == 1)

        q = db.next_queued()
        check("tomar de la cola", q is not None and q.status == TaskStatus.RUNNING)

        db.release_to_queued(q.id)
        check("devolver a la cola", db.get(q.id).status == TaskStatus.QUEUED)

        db.mark_running(q.id, "laptop1")
        check("contar intento", db.get(q.id).attempts == 1)

        db.mark_done(q.id, "/tmp/x")
        check("marcar completada", db.get(q.id).status == TaskStatus.DONE)
        check("guardar resultado", db.get(q.id).result == "/tmp/x")

        db.mark_failed("abc123", "boom", True)
        check("reintento vuelve a cola", db.get("abc123").status == TaskStatus.QUEUED)
        db.mark_failed("abc123", "boom", False)
        check("fallo definitivo", db.get("abc123").status == TaskStatus.FAILED)
        check("eventos registrados", len(db.events("abc123")) >= 4)


def test_artifacts() -> None:
    with tempfile.TemporaryDirectory() as d:
        payload = WorkerPayload(
            ok=True,
            text="hola",
            artifacts=[
                Artifact(name="tex.png", data_base64=base64.b64encode(b"pngdata").decode(), mime="image/png")
            ],
        )
        index = save_payload(Path(d), "task1", payload)
        check("texto guardado", Path(index["text_file"]).read_text() == "hola")
        check("binario guardado", Path(index["files"][0]["path"]).read_bytes() == b"pngdata")
        check("indice guardado", (Path(d) / "task1" / "index.json").is_file())


def test_process_manager() -> None:
    from orbit.process_manager import ProcessManager

    m = ProcessManager()
    entry = asyncio.run(m.start("fake", {}))
    check("backend sin comando listo", entry.ready)
    asyncio.run(m.stop_all())


def main() -> None:
    test_db()
    test_artifacts()
    test_process_manager()
    print(f"\n{passed} pasaron, {failed} fallaron")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
