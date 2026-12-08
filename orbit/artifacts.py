"""Resultados con soporte de archivos binarios.

Un worker puede devolver texto y/o archivos (PNG, GLB, JSON). El orquestador
guarda todo en results/<task_id>/ y expone un índice.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class Artifact(BaseModel):
    name: str
    data_base64: str = ""
    text: str = ""
    mime: str = "application/octet-stream"


class WorkerPayload(BaseModel):
    ok: bool
    text: str = ""
    artifacts: list[Artifact] = Field(default_factory=list)
    error: str = ""


def save_payload(root: Path, task_id: str, payload: WorkerPayload) -> dict[str, Any]:
    """Guarda texto y artefactos; devuelve el índice serializable."""
    folder = root / task_id
    folder.mkdir(parents=True, exist_ok=True)

    index: dict[str, Any] = {"ok": payload.ok, "text": payload.text, "files": []}
    if payload.text:
        (folder / "result.txt").write_text(payload.text, encoding="utf-8")
        index["text_file"] = str(folder / "result.txt")

    for artifact in payload.artifacts:
        safe = Path(artifact.name).name
        path = folder / safe
        if artifact.data_base64:
            path.write_bytes(base64.b64decode(artifact.data_base64))
        else:
            path.write_text(artifact.text, encoding="utf-8")
        index["files"].append({"name": safe, "path": str(path), "mime": artifact.mime})

    if payload.error:
        index["error"] = payload.error
    (folder / "index.json").write_text(
        __import__("json").dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return index
