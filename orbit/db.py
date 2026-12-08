"""Persistencia SQLite de tareas, reintentos y resultados."""

from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any

from .models import Task, TaskCreate, TaskStatus


class TaskDB:
    def __init__(self, path: str = "orbit.db") -> None:
        self.path = path
        self._lock = threading.RLock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    params TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    node TEXT,
                    result TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    at TEXT NOT NULL
                )
                """
            )

    def add(self, create: TaskCreate, task_id: str) -> Task:
        data = create.model_dump()
        data.pop("node", None)
        task = Task(**data, id=task_id, node=create.node)
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO tasks
                   (id, kind, prompt, params, status, attempts, node, result, error, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    task.id,
                    task.kind.value,
                    task.prompt,
                    json.dumps(task.params),
                    task.status.value,
                    task.attempts,
                    task.node,
                    None,
                    None,
                    task.created_at,
                    task.updated_at,
                ),
            )
        self.log(task_id, "INFO", f"Tarea creada: {task.kind.value}")
        return task

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> Task:
        return Task(
            id=row["id"],
            kind=row["kind"],
            prompt=row["prompt"],
            params=json.loads(row["params"] or "{}"),
            status=row["status"],
            attempts=row["attempts"],
            node=row["node"],
            result=row["result"],
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get(self, task_id: str) -> Task | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return self._row_to_task(row) if row else None

    def list(self, limit: int = 50, status: str | None = None) -> list[Task]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status=? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def next_queued(self) -> Task | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE status='queued' ORDER BY created_at LIMIT 1"
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE tasks SET status='running', updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (row["id"],),
            )
            row = conn.execute("SELECT * FROM tasks WHERE id=?", (row["id"],)).fetchone()
        task = self._row_to_task(row)
        self.log(task.id, "INFO", f"Asignada a nodo {task.node}")
        return task

    def release_to_queued(self, task_id: str) -> None:
        """Devuelve una tarea a la cola cuando no había nodo libre."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET status='queued', node=NULL, updated_at=CURRENT_TIMESTAMP WHERE id=? AND status='running'",
                (task_id,),
            )

    def mark_running(self, task_id: str, node: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET status='running', node=?, attempts=attempts+1, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (node, task_id),
            )
        self.log(task_id, "INFO", f"Enviada a {node}")

    def mark_done(self, task_id: str, result: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET status='done', result=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (result, task_id),
            )
        self.log(task_id, "INFO", "Completada")

    def mark_failed(self, task_id: str, error: str, retryable: bool) -> Task | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not row:
                return None
            attempts = row["attempts"]
            status = TaskStatus.QUEUED.value if retryable else TaskStatus.FAILED.value
            conn.execute(
                "UPDATE tasks SET status=?, error=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (status, error[:2000], task_id),
            )
            row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        task = self._row_to_task(row)
        self.log(task_id, "WARN", f"Falló (intento {attempts}): {error[:300]}")
        return task

    def log(self, task_id: str, level: str, message: str) -> None:
        from datetime import datetime, timezone

        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO events (task_id, level, message, at) VALUES (?, ?, ?, ?)",
                (task_id, level, message, datetime.now(timezone.utc).isoformat()),
            )

    def events(self, task_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE task_id=? ORDER BY id DESC LIMIT ?",
                (task_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]
