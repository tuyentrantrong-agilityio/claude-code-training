# Recapz user guide (T30)

For people who use Recapz in a browser: organization members and owners. It describes only
what the web app does today (checked against the code on 2026-12-08). Screens that show
"Coming soon" (Calendar, Folders, Connections, Your week, Interpreter, Desktop app) and the
disabled buttons marked "Comes later" (Share, Push to Slack, Push to Notion, Send to
webhook, Connect calendar) are not built; `15-status.md` explains why.

To try Recapz without a Google account, follow `10-demo.md`. It sets up demo data and a
developer sign-in form. The steps below are the same on a demo and on a real deployment,
except for signing in.

## 1. Sign in

1. An owner invites your email address (section 9). No email is sent, so the owner has to
   tell you.
2. Open Recapz and choose **Continue with Google**. Use the Google account with exactly the
   invited address.
3. If the address is not invited, the page says "This account is not invited" and no
   account is created. Ask an owner to invite that address.

Sign out from the organization menu at the top of the left rail (your organization name).
A session lasts 14 days by default.

## 2. Upload a recording

1. Open **Meetings** and choose **Upload** (also offered on Home when you have no meetings).
2. Pick or drop a file: `mp3`, `m4a`, `wav`, `mp4`, `webm`, `ogg` or `mov`, up to 500 MB
   (these limits are server settings).
3. The title is filled in from the file name; change it if you like. Choose the meeting
   language, English or Vietnamese.
4. The meeting appears under **Processing** and moves through Uploading, Transcribing,
   Summarizing and Filing. It then moves to **Ready**. You can leave the page; the list
   updates by itself.
5. If a stage fails the meeting goes to **Incomplete** with the reason and the stage. Open
   it or use **Retry** in the list to run the failed stage again. Nothing is duplicated.

The list has a search box (matches the title) and the tabs Ready, Processing and Incomplete
with their counts.

Recordings are sent to the AI services the server is configured with. In the demo these are
scripted fakes, so the transcript is a sample conversation, not what is said in the audio.

## 3. Read the report

Open a ready meeting. The header has the title (click it to rename), the participants, the
duration, the language and a **More** menu to download the transcript (`.txt`) or the recap
(`.md`). **Delete** removes the meeting, its recording, transcript, recap and search entries.

The recording player is on the right with a seek bar and playback speed. If the owners set a
retention limit and the audio is older than that, the page says "Recording deleted after N
days"; the transcript and recap stay.

**Recap tab**
- Summary. Choose **Edit**, change the text and **Save**. An edited summary is marked
  "Edited" and is never replaced when the recap runs again.
- Follow-ups. Tick the box when an item is done. Each has a timestamp button that jumps to
  that moment.
- Key points, chapters, highlights and questions raised, each with a timestamp. Clicking a
  timestamp moves the player and the transcript to that time.

**Transcript tab.** Every line with its speaker and time. Use **Search transcript** to filter
by words or speaker. Click a line to seek.

**People tab.** Who spoke and for how long (talk share). Click a name to rename a speaker;
suggestions show the members of your organization. If the new name is exactly the name or
email prefix of one member, the speaker is linked to that member and that member becomes the
owner of the follow-ups that name this speaker. Renamed speakers keep their name when the
meeting is processed again.

**Change language.** In the header, pick the other language and confirm. The transcript,
recap and search entries are created again in that language. Speaker names, an edited
summary and follow-ups already marked done are kept. Only the person who uploaded the
meeting and owners can do this, and not while it is processing.

**Ask about this meeting.** The panel on the right has suggested prompts and a box. It opens
Ask limited to this meeting (section 5).

## 4. Follow-ups

**Follow-ups** lists the follow-ups of ready meetings. The **To do** tab has the chips
**Mine** (assigned to you) and **Everyone**. Tick an item to mark it done, untick it to
reopen it. The number next to Follow-ups in the left rail is your open items. Each item has a
timestamp button that opens the meeting at that moment. The **Suggested** tab is empty until
suggested follow-ups are built.

Home shows the same items as **Needs you** (up to 4) and your 3 newest meetings.

## 5. Ask

**Ask** answers questions from your organization's meetings and from the documents you may
see.

1. Type a question (up to 2000 characters) or pick a starter, then press Enter or **Ask**.
   The answer streams in. **Stop** cancels it. The Ask bar on Home opens Ask with your
   question.
2. Numbered citations sit under the answer. A meeting citation opens the report at that
   moment; a document citation opens the document at that page or section.
3. If nothing relevant is found the answer says so instead of guessing.
4. Your chats are listed on the left of the Ask page. Each chat can be deleted. Chats are
   private to you.

**Scoped Ask.** From a report, use "Ask about this meeting". The chat searches only that
meeting and never documents, and the page shows "Asking about: <meeting>". Choose "Ask
across all meetings" to leave the scope.

Answers use only content you are allowed to see. Check a citation before relying on an
answer.

## 6. Documents and sharing

**Documents** holds reference files that Ask can cite next to meetings.

1. Choose **Upload** and pick a `txt`, `md`, `pdf` or `docx` file (up to 20 MB). Set the
   visibility: **Only me** or **Whole organization**. A title is optional.
2. The document shows Processing, then Ready, or Failed with a short reason (for example a
   password protected PDF or a file with no text). Failed files are not retried; upload a
   fixed file.
3. Tabs: All, Mine and **Shared with me** (documents of colleagues shared with the
   organization). There is a search box for the title.
4. Open a document to read its extracted sections. The owner can rename it, switch **Share
   with the organization** on or off, download the original, or delete it. Others can read
   and download shared documents, but not change them.

A private document is never visible to anyone else, not in lists, not in Ask answers and not
through MCP. Changing the visibility or deleting a document takes effect at once. Sharing a
meeting by link is not built; every member of the organization already sees all meetings.

## 7. Access tokens and Claude Code (MCP)

An access token lets Claude Code or Claude Desktop read your meetings, follow-ups and
documents and ask Recapz questions, through the `/mcp` endpoint. Details and the list of
tools are in `11-mcp.md`.

1. Open the organization menu at the top of the left rail and choose **Access tokens**.
2. Enter a name (for example "Claude Code on my laptop"), choose 30 days, 90 days or Never,
   and create the token.
3. Copy the token now (it starts with `rcz_`). It is shown once; Recapz keeps only a hash.
4. In a terminal, add the server to Claude Code (replace the address with your Recapz API):

   ```
   claude mcp add --transport http recapz http://localhost:8000/mcp --header "Authorization: Bearer <token>"
   ```

5. In Claude Code run `/mcp` to see that `recapz` is connected, then ask for example "Find
   my meetings about the release". Tools are read only; nothing is created or changed.
6. **Revoke** a token on the same page when you stop using it or think it leaked. It stops
   working at once. The list shows when each token was last used.

A token acts as you, in your organization, and works only on `/mcp`. Treat it like a
password and do not put it in a repository.

## 8. Delete your account

At the bottom of the **Access tokens** page, the **Delete account** section asks you to type
`delete my account`. This signs you out everywhere and removes your access tokens, your
private documents and your Ask chats. Meetings you uploaded and documents you shared with
the organization stay and show you as "Former member". It cannot be undone. The only owner
of an organization cannot delete the account; make another member an owner first.

## 9. Owner extras

Owners see **Admin** in the left rail (a member sees only a message there).

- **Invite people.** Admin, People: type an email, choose member or owner and press
  **Invite**. The invite is valid for 7 days by default. The person signs in with Google
  using that exact address. Pending invites are listed with their expiry and can be revoked.
- **Roles and removal.** Change a member between member and owner, or remove a member (this
  ends their sessions). An organization always keeps at least one owner.
- **Preview as member.** The organization menu has "Preview as member" to see the app as a
  member sees it; it only changes what the page shows.
- **Retention setting.** How long recordings are kept is a server setting
  (`RECORDING_RETENTION_DAYS`, default 0 = keep forever), not a screen. When it is above 0
  the audio of older meetings is deleted about once an hour; transcripts, recaps and search
  stay. Ask whoever runs the server to change it (`13-deployment.md`).
- **Jobs view.** There is no screen for background jobs. Owners can open
  `/api/v1/admin/jobs` (signed in, in the browser) to see recent jobs with their state,
  attempts and error type, and filter with `?state=failed` or `?meeting_id=<id>`. It never
  shows error messages or meeting text. For tracing a failed meeting see
  `docs/claude/backend.md`.
