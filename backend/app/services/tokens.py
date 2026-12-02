"""Personal access tokens for the MCP endpoint.

The plain token is shown once, when it is created. Only its SHA-256 hash is stored (the
same way session ids are), so a leaked database does not leak usable tokens.
"""

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import hash_token
from app.db.models.public import ApiToken, Membership, Organization, User

TOKEN_PREFIX = "rcz_"
PREFIX_LENGTH = 10  # "rcz_" plus six random characters
MAX_NAME_LENGTH = 80
EXPIRY_CHOICES = (30, 90)  # days; None means the token never expires


class TokenOut(BaseModel):
    id: str
    name: str
    prefix: str
    status: Literal["active", "expired"]
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None


class TokenCreatedOut(TokenOut):
    token: str  # the plain token, returned only by the create call


class TokensOut(BaseModel):
    items: list[TokenOut]


@dataclass(frozen=True)
class TokenPrincipal:
    """Who a valid token acts as: the token owner in the organization it was created for."""

    user_id: uuid.UUID
    user_name: str
    organization_id: uuid.UUID
    schema_name: str
    role: str


def token_not_found() -> AppError:
    return AppError("token_not_found", "Token not found.", status_code=404)


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def to_out(row: ApiToken, now: datetime) -> TokenOut:
    expired = row.expires_at is not None and row.expires_at <= now
    return TokenOut(
        id=str(row.id),
        name=row.name,
        prefix=row.prefix,
        status="expired" if expired else "active",
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        expires_at=row.expires_at,
    )


async def create_token(
    db: AsyncSession,
    user_id: uuid.UUID,
    organization_id: uuid.UUID,
    name: str,
    expires_in_days: int | None,
) -> TokenCreatedOut:
    """Store a new token and return it with the plain value. Caller commits."""
    now = datetime.now(UTC)
    plain = new_token()
    row = ApiToken(
        user_id=user_id,
        organization_id=organization_id,
        name=name,
        token_hash=hash_token(plain),
        prefix=plain[:PREFIX_LENGTH],
        expires_at=None if expires_in_days is None else now + timedelta(days=expires_in_days),
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return TokenCreatedOut(**to_out(row, now).model_dump(), token=plain)


async def list_tokens(
    db: AsyncSession, user_id: uuid.UUID, organization_id: uuid.UUID
) -> TokensOut:
    """The user's tokens that are not revoked, newest first."""
    rows = await db.scalars(
        select(ApiToken)
        .where(
            ApiToken.user_id == user_id,
            ApiToken.organization_id == organization_id,
            ApiToken.revoked_at.is_(None),
        )
        .order_by(ApiToken.created_at.desc(), ApiToken.id)
    )
    now = datetime.now(UTC)
    return TokensOut(items=[to_out(r, now) for r in rows])


async def revoke_token(
    db: AsyncSession, user_id: uuid.UUID, organization_id: uuid.UUID, token_id: uuid.UUID
) -> None:
    """Revoke one of the user's own tokens. Caller commits."""
    result = await db.execute(
        update(ApiToken)
        .where(
            ApiToken.id == token_id,
            ApiToken.user_id == user_id,
            ApiToken.organization_id == organization_id,
            ApiToken.revoked_at.is_(None),
        )
        .values(revoked_at=func.now())
    )
    if result.rowcount == 0:  # type: ignore[attr-defined]
        raise token_not_found()


async def authenticate(db: AsyncSession, plain: str) -> TokenPrincipal | None:
    """The principal for a valid token, or None (unknown, revoked, expired or no longer a member).

    A valid token gets last_used_at set. Caller commits.
    """
    stmt = (
        select(ApiToken.id, User.id, User.name, Organization.id, Organization.schema_name)
        .add_columns(Membership.role)
        .select_from(ApiToken)
        .join(User, User.id == ApiToken.user_id)
        .join(Organization, Organization.id == ApiToken.organization_id)
        .join(
            Membership,
            (Membership.user_id == ApiToken.user_id)
            & (Membership.organization_id == ApiToken.organization_id),
        )
        .where(
            ApiToken.token_hash == hash_token(plain),
            ApiToken.revoked_at.is_(None),
            (ApiToken.expires_at.is_(None)) | (ApiToken.expires_at > func.now()),
        )
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        return None
    token_id, user_id, user_name, org_id, schema_name, role = row
    await db.execute(
        update(ApiToken).where(ApiToken.id == token_id).values(last_used_at=func.now())
    )
    return TokenPrincipal(user_id, user_name, org_id, schema_name, role)
