"""Modelos de datos de Orbit."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class TaskKind(str, Enum):
    CODE = "code"
    TEXTURES = "textures"
    VISION = "vision"
    MODEL3D = "model3d"


class TaskCreate(BaseModel):
    kind: TaskKind
    prompt: str = Field(min_length=1)
    params: dict = Field(default_factory=dict)
    node: str | None = None


class Task(TaskCreate):
    id: str
    status: TaskStatus = TaskStatus.QUEUED
    attempts: int = 0
    node: str | None = None
    result: str | None = None
    error: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class WorkerRequest(BaseModel):
    task_id: str
    kind: TaskKind
    prompt: str
    params: dict = Field(default_factory=dict)


class WorkerResult(BaseModel):
    task_id: str
    ok: bool
    result: str = ""
    error: str = ""
    artifacts: list[dict] = Field(default_factory=list)
