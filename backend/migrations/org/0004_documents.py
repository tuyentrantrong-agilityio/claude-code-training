"""documents: reference documents that Ask can cite

Adds the documents table. Document chunks live in search_chunks (source_type
'document'), so meeting_id and the time columns become nullable there and a check
keeps each row either a meeting chunk or a document chunk. Citations and jobs get a
document_id the same way.
"""

from alembic import op

revision = "0004_documents"
down_revision = "0003_reliability_retention"
branch_labels = None
depends_on = None

TS = "timestamptz NOT NULL DEFAULT now()"
PK = "id uuid PRIMARY KEY DEFAULT gen_random_uuid()"
DOCUMENT = "document_id uuid REFERENCES documents (id) ON DELETE CASCADE"
ACTIVE = "state IN ('queued', 'running')"

SOURCE_CHECK = (
    "(source_type = 'meeting' AND meeting_id IS NOT NULL AND document_id IS NULL "
    "AND start_ms IS NOT NULL AND end_ms IS NOT NULL) OR "
    "(source_type = 'document' AND document_id IS NOT NULL AND meeting_id IS NULL)"
)
CITATION_CHECK = (
    "(meeting_id IS NOT NULL AND document_id IS NULL) OR "
    "(meeting_id IS NULL AND document_id IS NOT NULL)"
)
OLD_KINDS = "'decode', 'transcribe', 'recap', 'index', 'cleanup'"
NEW_KINDS = OLD_KINDS + ", 'index_document'"

UPGRADE = [
    f"""CREATE TABLE documents (
        {PK},
        title text NOT NULL,
        filename text NOT NULL,
        mime_type text,
        size_bytes bigint NOT NULL,
        storage_key text NOT NULL,
        owner_id uuid NOT NULL,
        visibility text NOT NULL DEFAULT 'private' CONSTRAINT ck_documents_visibility
            CHECK (visibility IN ('private', 'org')),
        status text NOT NULL DEFAULT 'processing' CONSTRAINT ck_documents_status
            CHECK (status IN ('processing', 'ready', 'failed')),
        error text,
        created_at {TS},
        updated_at {TS}
    )""",
    "CREATE INDEX ix_documents_owner_id ON documents (owner_id)",
    "CREATE INDEX ix_documents_created_at_id ON documents (created_at DESC, id DESC)",
    # search_chunks
    "ALTER TABLE search_chunks ALTER COLUMN meeting_id DROP NOT NULL",
    "ALTER TABLE search_chunks ALTER COLUMN start_ms DROP NOT NULL",
    "ALTER TABLE search_chunks ALTER COLUMN end_ms DROP NOT NULL",
    "ALTER TABLE search_chunks ADD COLUMN source_type text NOT NULL DEFAULT 'meeting'",
    f"ALTER TABLE search_chunks ADD COLUMN {DOCUMENT}",
    "ALTER TABLE search_chunks ADD COLUMN page integer",
    f"ALTER TABLE search_chunks ADD CONSTRAINT ck_search_chunks_source CHECK ({SOURCE_CHECK})",
    "ALTER TABLE search_chunks ADD CONSTRAINT uq_search_chunks_document_id "
    "UNIQUE (document_id, seq)",
    "CREATE INDEX ix_search_chunks_document_id ON search_chunks (document_id)",
    # citations
    "ALTER TABLE citations ALTER COLUMN meeting_id DROP NOT NULL",
    f"ALTER TABLE citations ADD COLUMN {DOCUMENT}",
    "ALTER TABLE citations ADD COLUMN page integer",
    f"ALTER TABLE citations ADD CONSTRAINT ck_citations_source CHECK ({CITATION_CHECK})",
    "CREATE INDEX ix_citations_document_id ON citations (document_id)",
    # jobs
    f"ALTER TABLE jobs ADD COLUMN {DOCUMENT}",
    "ALTER TABLE jobs DROP CONSTRAINT ck_jobs_kind",
    f"ALTER TABLE jobs ADD CONSTRAINT ck_jobs_kind CHECK (kind IN ({NEW_KINDS}))",
    f"CREATE UNIQUE INDEX uq_jobs_active_document_kind ON jobs (document_id, kind) WHERE {ACTIVE}",
]

DOWNGRADE = [
    "DELETE FROM jobs WHERE document_id IS NOT NULL",
    "DELETE FROM citations WHERE document_id IS NOT NULL",
    "DELETE FROM search_chunks WHERE source_type = 'document'",
    "DROP INDEX IF EXISTS uq_jobs_active_document_kind",
    "ALTER TABLE jobs DROP CONSTRAINT ck_jobs_kind",
    f"ALTER TABLE jobs ADD CONSTRAINT ck_jobs_kind CHECK (kind IN ({OLD_KINDS}))",
    "ALTER TABLE jobs DROP COLUMN document_id",
    "DROP INDEX IF EXISTS ix_citations_document_id",
    "ALTER TABLE citations DROP CONSTRAINT ck_citations_source",
    "ALTER TABLE citations DROP COLUMN page",
    "ALTER TABLE citations DROP COLUMN document_id",
    "ALTER TABLE citations ALTER COLUMN meeting_id SET NOT NULL",
    "DROP INDEX IF EXISTS ix_search_chunks_document_id",
    "ALTER TABLE search_chunks DROP CONSTRAINT uq_search_chunks_document_id",
    "ALTER TABLE search_chunks DROP CONSTRAINT ck_search_chunks_source",
    "ALTER TABLE search_chunks DROP COLUMN page",
    "ALTER TABLE search_chunks DROP COLUMN document_id",
    "ALTER TABLE search_chunks DROP COLUMN source_type",
    "ALTER TABLE search_chunks ALTER COLUMN end_ms SET NOT NULL",
    "ALTER TABLE search_chunks ALTER COLUMN start_ms SET NOT NULL",
    "ALTER TABLE search_chunks ALTER COLUMN meeting_id SET NOT NULL",
    "DROP TABLE IF EXISTS documents",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
