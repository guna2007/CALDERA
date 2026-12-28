import hashlib
import json
import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Key = Annotated[str, Field(pattern=r"^[\w.:-]{1,128}$")]
Scenarios = Literal["pool", "cascade", "deploy", "ambiguous", "cache", "outage"]
patterns = [
    r"(?i)\b(?:authorization|cookie|set-cookie)[\x22\x27]*\s*[:=][^\r\n]*",
    r"(?i)\b(?:bearer\s+|(?:password|passwd|pwd|(?:client[_-]?)?secret|(?:refresh[_-]?|id[_-]?)?token|api[_-]?key|access_token|email|user(?:name)?)['\x22]*\s*[:=]\s*)(?:\x22[^\x22]*\x22|'[^']*'|[^\s,;]+)",
    r"(?i)\b(?:sk-|gh[pousr]_|AKIA)[\w-]{8,}",
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+",
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
    r"(?<!\w)\+?\d(?:[ ()-]?\d){9,15}(?!\w)",
    r"(?i)\b\w+://[^/\s]+@",
    r"(?i)\beyJ[\w-]+\.[\w-]+\.[\w-]+",
    r"(?is)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
]
rules = list(map(re.compile, patterns))


def scrub(value):
    for rule in rules:
        value = rule.sub("[redacted]", value)
    return value


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @field_validator("*", mode="before")
    @classmethod
    def reject_nul(cls, value):
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("NUL is unsupported by PostgreSQL")
        return value


class Alert(Strict):
    source: Key
    external_id: Key | None = None
    occurred_at: datetime
    environment: Key
    service: Key
    severity: Literal["info", "warning", "error", "critical"]
    message: str = Field(min_length=1, max_length=65536)
    trace_id: Key | None = None
    deployment_id: Key | None = None
    stack_trace: str | None = Field(None, max_length=250000)

    @field_validator("occurred_at", mode="before")
    @classmethod
    def utc(cls, v):
        if not isinstance(v, str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", v
        ):
            raise ValueError("UTC timestamp required")
        return datetime.fromisoformat(v)

    def clean(self):
        body = self.model_dump(mode="json", exclude_none=True)
        for key, value in body.items():
            if key in ("message", "stack_trace"):
                body[key] = scrub(value)
            elif key != "occurred_at" and scrub(value) != value:
                body[key] = "anon-" + digest(value)[:24]
        return body

    def keys(self):
        fingerprint = digest(self.clean())
        return (
            digest([self.source, self.environment, self.external_id])
            if self.external_id
            else fingerprint,
            fingerprint,
        )


class Review(Strict):
    revision: int = Field(ge=1)
    rating: Literal["helpful", "unhelpful"]
    corrected_cause: str | None = Field(None, max_length=500)
    resolution: str | None = Field(None, max_length=2000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=100)
    verified: bool = False
    resolve: bool = False
    supersede: str | None = Field(None, max_length=128)

    @model_validator(mode="after")
    def check(self):
        if self.verified and not (
            self.evidence_ids
            and (self.corrected_cause or "").strip()
            and (self.resolution or "").strip()
        ):
            raise ValueError("Verification requires cause, resolution and evidence")
        if self.supersede and not self.verified:
            raise ValueError("Verification required")
        return self


class Demo(Strict):
    scenario_id: Scenarios
