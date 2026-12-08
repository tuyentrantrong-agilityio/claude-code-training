# Recapz data model (T31)

Status: **Implemented** (checked against `backend/app/db/models` and the migrations on
2026-12-08). PostgreSQL, one `public` schema for identity and one `org_<id>` schema per
organization (see `03-architecture.md` section 3). Columns and tables marked *(later)* do
not exist yet.

Migrations (`backend/migrations`, run by `python -m app.db.cli migrate`, which upgrades
`public` first and then every organization schema):

| Folder | Revision | Adds |
|---|---|---|
| `public` | `0001_public_baseline` | extensions (`pgcrypto`, `citext`, `vector`), organizations, users, memberships, invites, sessions |
| `public` | `0002_api_tokens` | `api_tokens` |
| `org` | `0001_org_baseline` | meetings, recordings, meeting_participants, transcript_segments, recap_items, follow_ups, jobs, usage_events |
| `org` | `0002_search_and_ask` | search_chunks, conversations, messages, citations |
| `org` | `0003_reliability_retention` | `recordings.audio_expired_at`, `recordings.audio_retention_days` |
| `org` | `0004_documents` | documents, document columns on search_chunks, citations and jobs |

Conventions: `id` is `uuid` (default `gen_random_uuid()`), every table has `created_at`
and `updated_at` (`timestamptz`), times inside a recording are integer milliseconds from
the start (`*_ms`), enums are `text` with a `CHECK` constraint.

## 1. ERD

```mermaid
erDiagram
    organizations ||--o{ memberships : has
    users ||--o{ memberships : has
    organizations ||--o{ invites : has
    users ||--o{ sessions : has
    users ||--o{ api_tokens : has

    meetings ||--o| recordings : has
    meetings ||--o{ transcript_segments : has
    meetings ||--o{ recap_items : has
    meetings ||--o{ follow_ups : has
    meetings ||--o{ meeting_participants : has
    meetings ||--o{ jobs : runs
    meetings ||--o{ search_chunks : indexed_as
    documents ||--o{ search_chunks : indexed_as
    documents ||--o{ jobs : runs
    conversations ||--o{ messages : has
    messages ||--o{ citations : has
    citations }o--o| meetings : points_to
    citations }o--o| documents : points_to
```

## 2. Schema `public`

### organizations
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| name | text not null | |
| schema_name | text unique not null | `org_<short id>` |

### users
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| email | citext unique not null | Google account email |
| name | text not null | |
| google_sub | text unique | Google subject id, set on first sign-in |
| last_sign_in_at | timestamptz | |

### memberships
| Column | Type | Notes |
|---|---|---|
| organization_id | uuid FK organizations | PK part |
| user_id | uuid FK users | PK part |
| role | text | `owner`, `member` |

### invites
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| organization_id | uuid FK organizations | |
| email | citext not null | unique per organization while pending |
| role | text | `owner`, `member` |
| invited_by | uuid FK users | |
| expires_at | timestamptz not null | |
| accepted_at | timestamptz | null while pending |
| revoked_at | timestamptz | |

### sessions
| Column | Type | Notes |
|---|---|---|
| id | text PK | random token hash, cookie holds the token |
| user_id | uuid FK users | |
| organization_id | uuid FK organizations | active organization |
| user_agent | text | shown as device in Admin later |
| expires_at | timestamptz not null | |
| revoked_at | timestamptz | |

### api_tokens
Personal access tokens for the MCP endpoint (`11-mcp.md`). A token acts as its owner in
one organization and can only read.

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| user_id | uuid FK users | token owner |
| organization_id | uuid FK organizations | the organization the token was created in; its schema comes from `organizations.schema_name` |
| name | text not null | label chosen by the user |
| token_hash | text unique not null | SHA-256 of the token; the plain token is never stored |
| prefix | text not null | first 10 characters (`rcz_` plus 6), only to tell tokens apart in the list |
| created_at | timestamptz | |
| last_used_at | timestamptz | set on each accepted MCP request |
| expires_at | timestamptz | null: never expires |
| revoked_at | timestamptz | set by revoking; a revoked token is rejected at once |

Index on `(user_id, organization_id)`. The table has no `updated_at`: rows only change
through `last_used_at` and `revoked_at`.

## 3. Schema `org_<id>` (one per organization)

### meetings
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| title | text not null | file name without extension by default |
| source | text | `upload`, `bot`, `desktop` |
| platform | text | `file`, `meet`, `zoom`, `teams`, `desktop` |
| language | text | `en`, `vi` |
| status | text | `processing`, `ready`, `incomplete` |
| stage | text | `uploading`, `transcribing`, `summarizing`, `filing` |
| error | text | reason shown when incomplete |
| started_at | timestamptz | meeting start (upload time for files) |
| duration_ms | integer | set after decode |
| owner_id | uuid | user id from `public.users` |
| summary | text | editable |
| summary_edited_at | timestamptz | |
| folder_id | uuid | *(later)* FK folders |
| deleted_at | timestamptz | soft delete before the cleanup job |

Index: `(status, started_at desc)`. Title search (`q`) is a case-insensitive substring match without a dedicated index.

### recordings
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| meeting_id | uuid FK meetings unique | |
| original_path | text | storage key of the uploaded file |
| audio_path | text | normalized audio |
| mime_type | text | |
| size_bytes | bigint | |
| expires_at | timestamptz | retention |
| audio_expired_at | timestamptz | set by the cleanup job when the audio files were deleted (paths are then null) |
| audio_retention_days | integer | the `RECORDING_RETENTION_DAYS` limit that applied |

### meeting_participants
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| meeting_id | uuid FK meetings | |
| speaker_label | text | label from diarization, for example `speaker_0` |
| display_name | text | name shown in the UI, editable |
| user_id | uuid | set when matched to a member |
| attended | boolean | *(later)* from calendar or bot |

### transcript_segments
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| meeting_id | uuid FK meetings | |
| seq | integer | order in the meeting, unique per meeting |
| start_ms | integer | |
| end_ms | integer | |
| participant_id | uuid FK meeting_participants | |
| text | text not null | |
| text_vi | text | *(later)* translation for interpreted meetings |

Index: `(meeting_id, start_ms)`. Transcript search in the report (`?q=`) is a case-insensitive substring match; the full-text index lives on `search_chunks`, not here.

### recap_items
One table for the recap lists that share the same shape.

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| meeting_id | uuid FK meetings | |
| kind | text | `key_point`, `chapter`, `highlight`, `question` |
| seq | integer | display order |
| at_ms | integer | must fall inside the meeting |
| title | text | key points and chapters |
| text | text | |

### follow_ups
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| meeting_id | uuid FK meetings | |
| text | text not null | |
| owner_name | text | as said in the meeting |
| owner_user_id | uuid | matched member, nullable |
| at_ms | integer | |
| state | text | `open`, `done` |
| origin | text | `recap` (MVP), `suggested` *(later)* |
| suggestion_state | text | *(later)* `new`, `acknowledged`, `ignored` |
| done_at | timestamptz | |

Index: `(owner_user_id, state)`.

### search_chunks
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| source_type | text | `meeting` (default) or `document` |
| meeting_id | uuid FK meetings | null for a document chunk |
| document_id | uuid FK documents | null for a meeting chunk; `ON DELETE CASCADE` |
| seq | integer | order inside the meeting or the document |
| start_ms | integer | meeting chunks only |
| end_ms | integer | meeting chunks only |
| page | integer | document chunks only: page of a PDF, section number for other types |
| text | text | joined segments with speaker names, or a slice of the document |
| tsv | tsvector | generated from text |
| embedding | vector | no fixed dimension yet (exact cosine scan); the column is set to `vector(n)` once the embedding model is final |

Index: GIN on `tsv`. No HNSW index yet: it needs a fixed dimension (`EMBEDDING_DIMENSIONS`, default 1536) and is a follow-up to T36. Unique `(meeting_id, seq)` and
`(document_id, seq)`. Check `ck_search_chunks_source`: a row is either a meeting chunk
(`meeting_id` and the times set, no `document_id`) or a document chunk (`document_id` set,
no `meeting_id`).

### documents
Reference files that Ask can cite (migration `0004_documents`).

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| title | text not null | file name without extension by default |
| filename | text not null | original name; its extension decides how the text is read |
| mime_type | text | from the extension, not from the client |
| size_bytes | bigint not null | |
| storage_key | text not null | key of the original file in storage |
| owner_id | uuid not null | user id from `public.users` |
| visibility | text | `private` (default, owner only) or `org` (whole organization) |
| status | text | `processing`, `ready`, `failed` |
| error | text | short reason shown when `failed` |

Index: `owner_id`, `(created_at desc, id desc)`. Only the owner changes visibility or title
and deletes. Deleting a document removes its chunks, its citations and its jobs
(`ON DELETE CASCADE`); the file is removed from storage after the commit.

### conversations, messages, citations
| Table | Columns |
|---|---|
| conversations | id, user_id, scope_meeting_id (null for all meetings), title |
| messages | id, conversation_id, role (`user`, `assistant`), text, status (`streaming`, `done`, `failed`) |
| citations | id, message_id, meeting_id (null for a document), document_id (null for a meeting), chunk_id, at_ms, page, seq. Check: exactly one of `meeting_id` and `document_id` is set |

### jobs
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| meeting_id | uuid FK meetings | nullable for non-meeting jobs |
| document_id | uuid FK documents | set for `index_document` jobs; `ON DELETE CASCADE` |
| kind | text | `decode`, `transcribe`, `recap`, `index`, `cleanup` (no meeting; queued about hourly per org when retention is on), `index_document` |
| state | text | `queued`, `running`, `succeeded`, `failed` |
| attempts | integer | |
| run_after | timestamptz | backoff |
| last_error | text | |
| locked_by | text | worker id |
| locked_at | timestamptz | |

Index: `(state, run_after)`. Unique `(meeting_id, kind)` and unique `(document_id, kind)`
among active jobs keep a stage from running twice.

### usage_events
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| meeting_id | uuid | nullable; set to null when the meeting is deleted, the row is kept |
| function | text | `stt_batch`, `llm`, `embedding`, ... |
| provider | text | |
| units | numeric | seconds of audio or tokens |
| unit_kind | text | `audio_seconds`, `input_tokens`, `output_tokens` |

### audit_log *(later)*
id, actor_user_id, action, target, details (jsonb).

### Later phases
folders, calendar_connections (encrypted refresh token), calendar_events, bot_sessions,
integrations, shares. They are designed in the task that needs them.

## 4. Rules enforced by the database

- `transcript_segments.start_ms <= end_ms`, `at_ms >= 0` (upper bound checked in code
  against `meetings.duration_ms`).
- `ON DELETE CASCADE` from meetings to every child table.
- Unique `(meeting_id, seq)` on segments and unique `(meeting_id, kind, seq)` on recap
  items so a retried stage replaces rows instead of duplicating them (delete then insert in
  one transaction).
