"""Structured decisions and persistent summaries for Master turns."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["reply"]
    text: Text
    goal: Text | None = None
    decisions: list[Text] = Field(default_factory=list)


class Build(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["build"]
    goal: Text
    decisions: list[Text] = Field(default_factory=list)


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["start_preview", "stop_preview", "preview_status"]
    port: int | None = Field(default=None, ge=1024, le=65535)


Decision = Annotated[Reply | Build | Preview, Field(discriminator="action")]


class MasterAgentTurn(BaseModel):
    """Persistable summary of one Master Agent turn."""

    model_config = ConfigDict(extra="forbid")

    user_message: str
    assistant_response: str
    action: str
    detected_goal: str | None = None
    detected_decisions: list[str] = Field(default_factory=list)
    provider: str | None = None
    model: str | None = None
