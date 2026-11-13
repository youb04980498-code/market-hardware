"""Request bodies of the public Auth API."""
from pydantic import BaseModel, ConfigDict, Field


class Register(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(min_length=3, max_length=120, pattern=r'^[a-zA-Z0-9_.@+\-]+$')
    email: str = Field(max_length=200, pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
    password: str = Field(min_length=12, max_length=128)
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)


class Login(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=128)


class Refresh(BaseModel):
    model_config = ConfigDict(extra='forbid')
    refresh_token: str | None = Field(default=None, min_length=32, max_length=256)
