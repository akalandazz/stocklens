"""Contracts shared by both run types (research and discovery). Only what both need."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ResearchModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
