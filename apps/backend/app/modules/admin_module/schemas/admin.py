from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, AfterValidator

# bcrypt не принимает пароли длиннее 72 байт — ограничиваем длину здесь,
# чтобы не получить ValueError при хешировании.
def _bcrypt_length(value: str) -> str:
    if len(value.encode()) > 72:
        raise ValueError("Password exceeds bcrypt byte limit")
    return value


Password = Annotated[str, Field(min_length=6, max_length=72), AfterValidator(_bcrypt_length)]


class AdminBase(BaseModel):
    username: str = Field(min_length=1, max_length=255)


class AdminCreate(AdminBase):
    password: Password


class AdminPatch(BaseModel):
    """Частичное обновление: смена пароля и/или активности."""

    password: Password | None = None
    is_active: bool | None = None


class AdminRead(AdminBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
