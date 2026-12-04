"""Account deletion (privacy).

What goes: sessions, personal access tokens, memberships, the user's private documents and
their Ask conversations. What stays for the organization: meetings the user uploaded and
documents shared with the organization. The user row is kept, anonymized, so those records
still point at someone; the app shows that person as "Former member".
"""

import logging
import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.models.org import Conversation, Document, FollowUp, MeetingParticipant
from app.db.models.public import ApiToken, Invite, Membership, Organization, User
from app.db.models.public import Session as SessionRow
from app.db.session import tenant_session

logger = logging.getLogger(__name__)

CONFIRM_PHRASE = "delete my account"
FORMER_MEMBER = "Former member"


def confirmation_required() -> AppError:
    return AppError(
        "confirmation_required",
        f'Type "{CONFIRM_PHRASE}" to confirm.',
        status_code=400,
    )


async def _organizations(db: AsyncSession, user_id: uuid.UUID) -> list[tuple[uuid.UUID, str, str]]:
    """The user's organizations as (id, name, schema), memberships locked until commit."""
    await db.execute(select(Membership).where(Membership.user_id == user_id).with_for_update())
    rows = await db.execute(
        select(Organization.id, Organization.name, Organization.schema_name)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(Membership.user_id == user_id)
        .order_by(Organization.created_at, Organization.id)
    )
    return [(oid, name, schema) for oid, name, schema in rows]


async def _check_not_last_owner(
    db: AsyncSession, user_id: uuid.UUID, orgs: list[tuple[uuid.UUID, str, str]]
) -> None:
    for org_id, name, _ in orgs:
        mine = await db.scalar(
            select(Membership.role).where(
                Membership.organization_id == org_id, Membership.user_id == user_id
            )
        )
        if mine != "owner":
            continue
        others = await db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.organization_id == org_id,
                Membership.role == "owner",
                Membership.user_id != user_id,
            )
        )
        if not others:
            raise AppError(
                "last_owner",
                f"You are the only owner of {name}. Make another member an owner first.",
                status_code=409,
                details={"organization": name},
            )


async def _clean_organization(schema: str, user_id: uuid.UUID) -> list[str]:
    """Remove the user's private data in one org schema; returns document storage keys.

    Safe to run again: a retry after a failed request finds nothing left to remove.
    """
    async with tenant_session(schema) as session:
        keys = list(
            await session.scalars(
                delete(Document)
                .where(Document.owner_id == user_id, Document.visibility == "private")
                .returning(Document.storage_key)
            )
        )
        await session.execute(delete(Conversation).where(Conversation.user_id == user_id))
        await session.execute(
            update(FollowUp)
            .where(FollowUp.owner_user_id == user_id)
            .values(owner_name=FORMER_MEMBER)
        )
        await session.execute(
            update(MeetingParticipant)
            .where(MeetingParticipant.user_id == user_id)
            .values(display_name=FORMER_MEMBER)
        )
    return keys


async def delete_account(db: AsyncSession, user: User) -> list[str]:
    """Delete the account and commit. Returns stored file keys the caller removes after.

    Raises 409 last_owner when the user is the only owner of an organization. There is no
    audit log table yet, so nothing is recorded here (see docs/recapz/12-security.md).
    """
    user_id = user.id
    orgs = await _organizations(db, user_id)
    await _check_not_last_owner(db, user_id, orgs)
    keys: list[str] = []
    for _, _, schema in orgs:
        keys += await _clean_organization(schema, user_id)

    old_email = user.email
    anonymous_email = f"deleted-{user_id}@deleted.invalid"
    await db.execute(delete(ApiToken).where(ApiToken.user_id == user_id))
    await db.execute(delete(SessionRow).where(SessionRow.user_id == user_id))
    await db.execute(delete(Membership).where(Membership.user_id == user_id))
    await db.execute(
        update(Invite)
        .where(Invite.email == old_email, Invite.accepted_at.is_(None), Invite.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )
    await db.execute(update(Invite).where(Invite.email == old_email).values(email=anonymous_email))
    await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(email=anonymous_email, name=FORMER_MEMBER, google_sub=None, last_sign_in_at=None)
    )
    await db.commit()
    logger.info("account deleted user_id=%s", user_id)
    return keys
