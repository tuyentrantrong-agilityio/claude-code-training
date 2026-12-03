"""Readable text for the fake providers: short titles, a summary sentence and Ask excerpts.

Everything here is deterministic and works for English and Vietnamese. Vietnamese words are
written with unicode escapes to keep the source ASCII.
"""

import re

MAX_TITLE_WORDS = 8  # a longer sentence is shortened to its first clause, if it has one
MIN_CLAUSE_WORDS = 3

_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")
_GREETING_RE = re.compile(
    r"^(welcome|thanks|thank you|hi|hello|good morning|great|good|yes|"
    r"ch\u00e0o|xin ch\u00e0o|c\u1ea3m \u01a1n|t\u1ed1t|tuy\u1ec7t|\u0111\u01b0\u1ee3c|c\u00f3)\b",
    re.IGNORECASE,
)
# Words that start a second clause; a title may end just before one of them.
_CLAUSE_WORDS = frozenset(
    {"but", "so", "and", "because", "otherwise", "if", "before", "while", "with"}
    | {"nh\u01b0ng", "n\u00ean", "v\u00e0", "n\u1ebfu", "v\u00ec", "trong", "v\u1edbi", "theo"}
)
_TRAILING_PARTICLES = (
    "nh\u00e9",
    "nh\u1ec9",
    "\u1ea1",
    "\u0111i",
    "kh\u00f4ng",
    "ch\u1ee9",
    "sao",
    "th\u00ec",
)
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*")
_LIST_MARK_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_LANGUAGE_RE = re.compile(r"Write all text in (\w+)")


def strip_markdown_marks(text: str) -> str:
    """Drop a leading heading or list marker so a quoted line reads as plain text."""
    return _LIST_MARK_RE.sub("", _HEADING_RE.sub("", text, count=1), count=1).strip()


def _clean(sentence: str) -> str:
    words = sentence.strip().rstrip(".,;:!?").split()
    while len(words) > 1 and words[-1].lower() in _TRAILING_PARTICLES:
        words.pop()
    return " ".join(words)


def _sentences(text: str) -> list[str]:
    return [s for s in (_clean(p) for p in _SENTENCE_END_RE.split(text.strip())) if s]


def _clause(sentence: str) -> str:
    """The sentence, or its first clause when the sentence is long and has one."""
    words = sentence.split()
    if len(words) <= MAX_TITLE_WORDS:
        return sentence
    for i, word in enumerate(words):
        bare = word.rstrip(",;")
        if word != bare and i + 1 >= MIN_CLAUSE_WORDS:
            return _clean(" ".join([*words[:i], bare]))
        if i >= MIN_CLAUSE_WORDS and bare.lower() in _CLAUSE_WORDS:
            return _clean(" ".join(words[:i]))
    return sentence  # no clause boundary: keep the whole sentence rather than cut a phrase


def short_title(text: str) -> str:
    """A short complete phrase taken from a spoken line (never cut in the middle of a clause)."""
    sentences = _sentences(text)
    if not sentences:
        return text.strip()
    topical = [s for s in sentences if len(s.split()) > 2 and not _GREETING_RE.match(s)]
    chosen = topical[0] if topical else max(sentences, key=lambda s: len(s.split()))
    title = _clause(chosen)
    return title[:1].upper() + title[1:]


def language_of(prompt: str) -> str:
    match = _LANGUAGE_RE.search(prompt)
    return "vi" if match and match.group(1) == "Vietnamese" else "en"


def summary_sentence(
    language: str, speakers: int, topics: list[str], follow_ups: int, questions: int
) -> str:
    """Two plain sentences: who talked about what, and what was noted."""
    first = topics[0] if topics else ""
    if language == "vi":
        head = (
            f"{speakers} ng\u01b0\u1eddi n\u00f3i \u0111\u00e3 trao \u0111\u1ed5i "
            f"{max(len(topics), 1)} ch\u1ee7 \u0111\u1ec1"
        )
        if first:
            head += f', b\u1eaft \u0111\u1ea7u v\u1edbi "{first}"'
        return (
            f"{head}. Cu\u1ed9c h\u1ecdp ghi nh\u1eadn {follow_ups} vi\u1ec7c c\u1ea7n l\u00e0m "
            f"v\u00e0 {questions} c\u00e2u h\u1ecfi."
        )
    people = "speaker" if speakers == 1 else "speakers"
    count = max(len(topics), 1)
    head = f"{speakers} {people} talked through {count} {'topic' if count == 1 else 'topics'}"
    if first:
        head += f', starting with "{first}"'
    todo = "follow-up" if follow_ups == 1 else "follow-ups"
    ask = "question" if questions == 1 else "questions"
    return f"{head}. They noted {follow_ups} {todo} and {questions} open {ask}."
