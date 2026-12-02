# Run the Recapz demo on a laptop

Status: how-to for local demos. No Google account and no AI keys are needed: sign-in
uses a local developer form, and speech to text, recaps, embeddings and Ask run on the
fake providers (see `backend/app/providers/fakes.py`). The transcripts are scripted
sample conversations, not real transcriptions of the audio.

## 1. What you need

- Git, Docker Desktop, Python 3.12 with `uv`, Node.js 22 with npm.
- ffmpeg and ffprobe on the PATH (the decode job uses them, also for the demo data).
  macOS: `brew install ffmpeg`. Windows: `winget install Gyan.FFmpeg`, then open a new
  terminal. Linux: `sudo apt install ffmpeg`.

## 2. Set up

Run every command from the repository root unless a `cd` is shown.

macOS and Linux:

```bash
cp .env.example .env
docker compose up -d db
cd backend
uv sync
uv run python -m app.db.cli migrate
```

Windows (PowerShell):

```powershell
Copy-Item .env.example .env
docker compose up -d db
cd backend
uv sync
uv run python -m app.db.cli migrate
```

Then open `.env` and change one line (keep `APP_ENV=development`):

```
DEV_LOGIN_ENABLED=true
```

Why: the developer sign-in is off by default, and the API refuses to start if it is on
while `APP_ENV` is anything but `development`. The provider settings in `.env.example`
already default to `fake`, so leave them as they are.

## 3. Create the demo data

From `backend/` (same command on every system):

```
uv run python -m app.db.cli seed-demo --org "Demo Team" --owner-email demo@recapz.local --owner-name "Demo Owner"
```

It takes a few seconds and creates:

- the organization "Demo Team", the active owner `demo@recapz.local` and two members
  (Maya Chen, Linh Tran);
- 4 meetings over the last two weeks: "Weekly product sync" and "Release planning"
  (English), two Vietnamese ones ("Hop ke hoach sprint" and "Duyet thiet ke dashboard"),
  each with its own scripted transcript, recap, follow-ups and search index;
- 1 meeting left Incomplete ("Duyet thiet ke dashboard", failed at transcription) so you
  can show Retry;
- 2 markdown documents indexed for Ask: "Release checklist" (shared with the
  organization, uploaded by Maya) and "Meeting habits" (private to the owner);
- 2 follow-ups already marked done.

The pipeline runs inside the command, so no worker is needed for the data itself. The
command prints the counts and the sign-in email at the end.

Running it again is safe: if the organization already has meetings or documents it
changes nothing and says so. To start over, use a new `--org` name, or reset the whole
database with `docker compose down -v` and repeat section 2.

Note: the demo documents and meetings are indexed with the fake embeddings. If you later
switch to real providers (section 6), create a fresh demo organization or upload new
files; the old fake vectors are ignored by real search.

## 4. Start the app

Open three terminals.

Terminal 1, API (from `backend/`):

```
uv run fastapi dev app/main.py
```

Terminal 2, worker (from `backend/`). It is needed for Retry, language changes and new
uploads or documents:

```
uv run python -m app.jobs.worker
```

Terminal 3, frontend (from the repository root):

```
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Under "Continue with Google" there is a small "Developer
sign-in" form marked "local development only". Enter `demo@recapz.local` and press
"Sign in". Any email that is an active user or has a pending invite works; other emails
get the same "This account is not invited" message as Google sign-in.

Port 8000 busy? Start the API with `--port 8001` and change the `/api` proxy target in
`frontend/vite.config.ts` to match (do not commit that change).

## 5. Click-through script (about 8 minutes)

1. **Home.** Show the greeting, the "Needs you" card (open follow-ups assigned to you)
   and "Recent meetings". Say: everything here was produced by the pipeline from four
   recordings.
2. **Meetings.** Open the list. Point at the Ready, Processing and Incomplete tabs and
   the counts (3 ready, 1 incomplete). Search for "sprint" to show the title search.
3. **Report, Recap tab.** Open "Release planning". Show the summary, key points,
   chapters, questions and follow-ups. The recordings are silent placeholders, so use
   the timestamps to show where each item comes from, not to play audio. The newest two
   meetings each have one follow-up already ticked as done.
4. **Report, Transcript tab.** Show speakers and times. Open "Weekly product sync" next:
   the conversation is different, which proves each meeting has its own transcript.
5. **Report, People tab.** Show the three speakers linked to members. Rename one speaker
   and note that the name carries into the transcript.
6. **Follow-ups.** Open the Follow-ups page, "To do" tab. Switch between "Mine" and
   "Everyone", then tick one item as done and watch the count in the side rail drop.
7. **Ask with citations.** Open Ask and type a short question that reuses words from the
   data, for example `release note` or `migration plan`. The answer streams in with
   numbered citations; click one to open the meeting at that moment or the document
   section. The fake assistant quotes the best matching excerpts, so short keyword
   questions work best.
8. **Documents.** Open Documents. "Release checklist" is shared by Maya, "Meeting habits"
   is private to you. Open one to show the extracted sections, then upload a small
   `.md` or `.txt` file and watch it become Ready (needs the worker).
9. **Incomplete and Retry.** Go to Meetings, Incomplete tab. "Duyet thiet ke dashboard"
   shows the reason "Transcription failed." Press Retry. It moves to Processing, the
   worker runs transcription, recap and indexing, and it becomes Ready with its own
   Vietnamese transcript (needs the worker).
10. **Language change.** Open "Weekly product sync", change the meeting language to
    Vietnamese in the header. It reprocesses (worker) and the same topic appears in
    Vietnamese. Change it back if you want the English version.

If something stays on Processing, check that the worker terminal is running.

## 6. Switch to real providers

The demo data always uses the fake providers. To run the app itself on real AI services,
put your keys in the local `.env` only (never commit it) and switch the functions you
want, as described in [09-ai-providers.md](09-ai-providers.md) and the comments in
`.env.example`:

```
PROVIDER_STT_BATCH=deepgram
PROVIDER_LLM=anthropic
PROVIDER_EMBEDDING=openai
```

Restart the API and the worker after changing `.env`. For real Google sign-in follow
[08-google-cloud-setup.md](08-google-cloud-setup.md) and set `DEV_LOGIN_ENABLED=false`
again; never enable developer sign-in outside a local development machine.
