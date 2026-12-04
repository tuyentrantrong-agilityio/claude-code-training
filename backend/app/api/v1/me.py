from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

from app.api.deps import SESSION_COOKIE, CsrfSession, Current, Db
from app.core.security import csrf_token
from app.core.settings import get_settings
from app.services import accounts
from app.services import meetings as meetings_svc

router = APIRouter(tags=["me"])


class UserOut(BaseModel):
    id: str
    email: str
    name: str


class OrganizationOut(BaseModel):
    id: str
    name: str


class MeOut(BaseModel):
    user: UserOut
    organization: OrganizationOut
    role: Literal["owner", "member"]
    csrf_token: str


@router.get("/me")
async def me(current: Current) -> MeOut:
    return MeOut(
        user=UserOut(id=str(current.user.id), email=current.user.email, name=current.user.name),
        organization=OrganizationOut(
            id=str(current.organization.id), name=current.organization.name
        ),
        role="owner" if current.role == "owner" else "member",
        csrf_token=csrf_token(get_settings().secret_key, current.session_id),
    )


class DeleteAccountIn(BaseModel):
    confirm: str


@router.delete("/me", status_code=204)
async def delete_me(body: DeleteAccountIn, current: CsrfSession, db: Db) -> Response:
    """Delete the signed-in user's account. See services/accounts.py for what is removed."""
    if body.confirm.strip() != accounts.CONFIRM_PHRASE:
        raise accounts.confirmation_required()
    keys = await accounts.delete_account(db, current.user)
    await meetings_svc.delete_files(keys)  # after the commit, like document delete
    response = Response(status_code=204)
    settings = get_settings()
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=settings.app_env != "development",
        samesite="lax",
    )
    return response
