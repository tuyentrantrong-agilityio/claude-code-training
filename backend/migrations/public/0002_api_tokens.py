"""api_tokens: personal access tokens for the MCP endpoint

Only the SHA-256 hash of a token is stored, like session ids. The prefix is the first
characters of the token and is only used to tell tokens apart in the list.
"""

from alembic import op

revision = "0002_api_tokens"
down_revision = "0001_public"
branch_labels = None
depends_on = None

STATEMENTS = [
    """CREATE TABLE public.api_tokens (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL REFERENCES public.users (id),
        organization_id uuid NOT NULL REFERENCES public.organizations (id),
        name text NOT NULL,
        token_hash text NOT NULL UNIQUE,
        prefix text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        last_used_at timestamptz,
        expires_at timestamptz,
        revoked_at timestamptz
    )""",
    "CREATE INDEX ix_api_tokens_user_id ON public.api_tokens (user_id, organization_id)",
]


def upgrade() -> None:
    for stmt in STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.api_tokens")
