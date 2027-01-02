"""Typed domain models and Pydantic boundary schemas for AI Primer Agent."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ItemType(StrEnum):
    TASK = "Task"
    ISSUE = "Issue"
    ERROR_REPORT = "Error Report"
    ENHANCEMENT = "Enhancement Request"


class ItemStatus(StrEnum):
    OPEN = "Open"
    SCHEDULED = "Scheduled"
    IN_PROGRESS = "In Progress"
    FAILED = "Failed"
    COMPLETED = "Completed"
    CLOSED = "Closed"
    REMOVED = "Removed"
    DELETED = "Deleted"


class Priority(StrEnum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class LlmTier(StrEnum):
    LOCAL = "Local"
    LAN = "LAN"
    CLOUD = "Cloud"


class TargetType(StrEnum):
    COMPUTER = "computer"
    CONNECTION = "connection"
    SERVICE = "service"
    URL = "url"
    FOLDER = "folder"
    DATABASE = "database"


class ScheduleType(StrEnum):
    ONE_OFF = "one_off"
    SCHEDULED = "scheduled"


EntityKind = Literal["project", "workspace", "connection", "service", "folder", "task", "enhancement"]


def normalize_win_path(raw: str | Path) -> str:
    text = str(raw or "").strip()
    return str(Path(text)).rstrip("\\/") if text else ""


@dataclass(frozen=True, slots=True)
class AuditStamp:
    updated_by: str
    updated_from: str
    updated_at: float


@dataclass(frozen=True, slots=True)
class ProjectRecord:
    id: int
    title: str
    folder_path: str
    platform: str
    status: str
    status_at: float = 0.0
    description: str = ""
    parent_project_id: int | None = None
    project_uuid: str = ""
    updated_by: str = ""
    updated_from: str = ""
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class WorkspaceRecord:
    id: int
    title: str
    target_type: str
    canonical_key: str
    short_name: str
    host: str = ""
    port: int | None = None
    protocol: str = "local"
    service_app: str = ""
    os_type: str = ""
    uri_or_path: str = ""
    project_id: int | None = None
    parent_workspace_id: int | None = None
    enabled: bool = True
    is_default: bool = False
    status: str = "Active"
    status_at: float = 0.0
    updated_by: str = ""
    updated_from: str = ""
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["name"] = self.title
        return data


@dataclass(frozen=True, slots=True)
class TaskRecord:
    id: int
    project_id: int
    title: str
    task_dir: str
    item_type: str = ItemType.TASK.value
    priority: str = Priority.MEDIUM.value
    status: str = ItemStatus.OPEN.value
    status_at: float = 0.0
    platform: str = ""
    description: str = ""
    comments: str = ""
    workspace_id: int | None = None
    parent_task_id: int | None = None
    schedule_type: str = ScheduleType.ONE_OFF.value
    schedule_cadence: str = ""
    schedule_time: str = ""
    app_area: str = ""
    ui_element: str = ""
    updated_by: str = ""
    updated_from: str = ""
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class LlmSlotRecord:
    slot: int
    name: str
    tier: str
    provider: str
    base_url: str
    model: str
    context_window: int = 32768
    max_tokens: int = 16384
    enabled: bool = True
    updated_by: str = ""
    updated_from: str = ""
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ProjectInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    folder_path: str = Field(min_length=1)
    title: str = Field(min_length=1)
    platform: str = "IT Services"
    description: str = ""
    status: str = ItemStatus.IN_PROGRESS.value

    @field_validator("folder_path")
    @classmethod
    def _clean_folder(cls, value: str) -> str:
        cleaned = normalize_win_path(value)
        if not cleaned:
            raise ValueError("folder_path must not be empty")
        return cleaned


class WorkspaceInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1)
    target_type: TargetType = TargetType.COMPUTER
    host: str = ""
    port: int | None = Field(default=None, ge=0, le=65535)
    protocol: str = "local"
    service_app: str = ""
    os_type: str = ""
    uri_or_path: str = ""
    project_id: int | None = None
    parent_workspace_id: int | None = None
    enabled: bool = True
    is_default: bool = False
    status: str = "Active"


class TaskInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    project_id: int = Field(ge=1)
    task_dir: str = Field(min_length=1)
    title: str = Field(min_length=1)
    item_type: ItemType = ItemType.TASK
    priority: Priority = Priority.MEDIUM
    status: ItemStatus = ItemStatus.OPEN
    platform: str = ""
    description: str = ""
    comments: str = ""
    workspace_id: int | None = None
    parent_task_id: int | None = None
    schedule_type: ScheduleType = ScheduleType.ONE_OFF
    schedule_cadence: str = ""
    schedule_time: str = ""
    app_area: str = ""
    ui_element: str = ""

    @field_validator("task_dir")
    @classmethod
    def _clean_task_dir(cls, value: str) -> str:
        cleaned = normalize_win_path(value)
        if not cleaned:
            raise ValueError("task_dir must not be empty")
        return cleaned


class LlmSlotInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    slot: int = Field(ge=1, le=9)
    name: str = Field(min_length=1)
    tier: LlmTier = LlmTier.LOCAL
    provider: str = "openai"
    base_url: str = ""
    model: str = ""
    context_window: int = Field(default=32768, ge=1024)
    max_tokens: int = Field(default=16384, ge=256)
    enabled: bool = True
