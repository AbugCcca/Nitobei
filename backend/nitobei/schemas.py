"""Document API input and output contracts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, HttpUrl, field_validator


class DocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    source_url: HttpUrl | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Title must not be blank")
        return value


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    source_url: str | None
    created_at: datetime


class DocumentDetailResponse(DocumentResponse):
    content: str | None
