"""Configuración de Orbit: nodes.json + variables de entorno."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_CONFIG = {
    "orchestrator": {
        "host": "0.0.0.0",
        "port": 8600,
        "poll_seconds": 1.0,
        "max_retries": 3,
        "results_dir": str(Path.home() / "orbit" / "results"),
    },
    "nodes": [],
}


@dataclass
class Config:
    data: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_CONFIG))
    path: Path | None = None

    @property
    def orch(self) -> dict[str, Any]:
        return self.data.get("orchestrator", DEFAULT_CONFIG["orchestrator"])

    @property
    def nodes(self) -> list[dict[str, Any]]:
        return self.data.get("nodes", [])

    def find_node(self, node_id: str) -> dict[str, Any] | None:
        return next((n for n in self.nodes if n.get("id") == node_id), None)

    def nodes_for(self, kind: str) -> list[dict[str, Any]]:
        return [n for n in self.nodes if kind in n.get("tasks", [])]


def _apply_env(data: dict[str, Any]) -> dict[str, Any]:
    """Variables de entorno que sobrescriben nodes.json (ORBIT_*)."""
    orch = data.setdefault("orchestrator", {})
    mapping = {
        "ORBIT_HOST": "host",
        "ORBIT_PORT": "port",
        "ORBIT_DB": "db_path",
        "ORBIT_RESULTS_DIR": "results_dir",
        "ORBIT_MAX_RETRIES": "max_retries",
        "ORBIT_MAX_CONCURRENT": "max_concurrent",
        "ORBIT_TASK_TIMEOUT": "task_timeout",
        "ORBIT_TOKEN": "token",
    }
    for env, key in mapping.items():
        value = os.environ.get(env)
        if value is None:
            continue
        if key in ("port", "max_retries", "max_concurrent"):
            orch[key] = int(value)
        elif key == "task_timeout":
            orch[key] = float(value)
        else:
            orch[key] = value
    return data


def load_config(path: str | os.PathLike | None = None) -> Config:
    data = _apply_env(data=json.loads(json.dumps(DEFAULT_CONFIG)))
    candidates = [
        Path(path) if path else None,
        Path(os.environ.get("ORBIT_CONFIG", "")),
        Path.cwd() / "nodes.json",
        Path.home() / "orbit" / "nodes.json",
    ]
    for candidate in candidates:
        if candidate and candidate.is_file():
            data = json.loads(candidate.read_text(encoding="utf-8"))
            merged = dict(DEFAULT_CONFIG)
            merged.update(data)
            return Config(data=_apply_env(merged), path=candidate)
    return Config(data=data)
