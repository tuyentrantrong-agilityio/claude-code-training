"""Short, user-facing failure reasons stored in meetings.error (no stack traces, no secrets)."""

DECODE_ERROR = "Could not read the audio in this file."
TRANSCRIBE_ERROR = "Transcription failed."
RECAP_ERROR = "Could not generate the recap."
INDEX_ERROR = "Could not index the meeting for search."

# Job kind -> reason shown when the job fails for good.
JOB_FAILURE_REASON = {
    "decode": DECODE_ERROR,
    "transcribe": TRANSCRIBE_ERROR,
    "recap": RECAP_ERROR,
    "index": INDEX_ERROR,
}
