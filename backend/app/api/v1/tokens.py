import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, field_validator

from app.api.deps import CsrfSession, Current, Db, limit_by_user
from app.services import tokens as svc

router = APIRouter(prefix="/me/tokens", tags=["tokens"])


class TokenIn(BaseModel):
    name: str
    expires_in_days: Literal[30, 90] | None = None  # null: never expires

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= svc.MAX_NAME_LENGTH:
            raise ValueError(f"name must be 1 to {svc.MAX_NAME_LENGTH} characters")
        return value


@router.get("")
async def list_tokens(current: Current, db: Db) -> svc.TokensOut:
    return await svc.list_tokens(db, current.user.id, current.organization.id)


@router.post("", status_code=201, dependencies=[Depends(limit_by_user("token_create"))])
async def create_token(body: TokenIn, current: CsrfSession, db: Db) -> svc.TokenCreatedOut:
    created = await svc.create_token(
        db, current.user.id, current.organization.id, body.name, body.expires_in_days
    )
    await db.commit()
    return created


@router.delete("/{token_id}", status_code=204)
async def revoke_token(token_id: uuid.UUID, current: CsrfSession, db: Db) -> Response:
    await svc.revoke_token(db, current.user.id, current.organization.id, token_id)
    await db.commit()
    return Response(status_code=204)
