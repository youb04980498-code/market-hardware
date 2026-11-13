"""Row shapes returned by psycopg (dict_row). The DDL lives in data/migrations/analytics."""
from datetime import datetime
from typing import Any, TypedDict
from uuid import UUID


class OperationalAlertRow(TypedDict):
    alert_id: UUID
    identity: str
    type: str
    severity: str
    source: str
    entity_reference: str
    details: dict[str, Any]
    first_detected_at: datetime
    last_observed_at: datetime
    status: str
    resolved_at: datetime | None
    acknowledged_at: datetime | None


class PipelineStatusRow(TypedDict):
    singleton: bool
    state: str
    checked_at: datetime
    last_success_at: datetime | None
    error_code: str | None
    metrics: dict[str, Any]
