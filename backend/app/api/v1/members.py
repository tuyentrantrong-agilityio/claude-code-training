from fastapi import APIRouter

from app.api.deps import Current
from app.db.session import tenant_session
from app.services import reports

router = APIRouter(prefix="/members", tags=["members"])


@router.get("")
async def list_members(current: Current) -> list[reports.MemberOut]:
    """Members of the signed-in organization (names only), for linking speakers."""
    async with tenant_session(current.schema_name) as session:
        return await reports.list_members(session, current.schema_name)
