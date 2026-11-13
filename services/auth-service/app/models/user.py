"""Row shapes returned by psycopg (dict_row). The DDL lives in data/migrations/postgres."""
from datetime import datetime
from typing import TypedDict
from uuid import UUID


class UserRow(TypedDict):
    user_id: int
    username: str
    email: str | None
    first_name: str
    last_name: str
    password_hash: str
    is_active: bool
    customer_id: int | None
    created_at: datetime


class RefreshSessionRow(TypedDict):
    session_id: UUID
    family_id: UUID
    user_id: int
    token_hash: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    rotated_to: UUID | None
