"""Knowledge lookups for the MCP tools: hybrid search hits and a complete Ask answer.

Both use the retrieval of the Ask pipeline (services.ask), so they see exactly the
meetings and documents the user may cite in the app.
"""

import uuid

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import get_settings
from app.providers.metering import MeteredLlm
from app.providers.registry import get_llm
from app.services import ask
from app.services.conversations import CitationOut, citation_out

SNIPPET_LENGTH = 400


class HitOut(CitationOut):
    snippet: str


class AnswerOut(BaseModel):
    answer: str
    citations: list[CitationOut]


def _snippet(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= SNIPPET_LENGTH else text[:SNIPPET_LENGTH] + "..."


async def search_hits(
    session: AsyncSession, user_id: uuid.UUID, query: str, limit: int
) -> list[HitOut]:
    """Best chunks for a query with citation info. No LLM call."""
    chunks = await ask.search(session, query, user_id, None, limit)
    return [HitOut(**citation_out(c).model_dump(), snippet=_snippet(c.text)) for c in chunks]


async def answer_question(session: AsyncSession, user_id: uuid.UUID, question: str) -> AnswerOut:
    """Run the Ask pipeline once and return the whole answer with its citations.

    Same retrieval, prompt, provider and citation rules as the chat, but nothing is
    stored as a conversation. Raises ProviderError when the provider fails.
    """
    chunks = await ask.search(session, question, user_id)
    if not chunks:
        return AnswerOut(answer=ask.not_found_text(False), citations=[])
    llm = MeteredLlm(get_llm(), session, None)
    pieces = llm.stream(
        ask.build_messages(question, chunks), max_tokens=get_settings().ask_max_tokens
    )
    raw = "".join([piece async for piece in pieces])
    citations = [citation_out(chunks[i]) for i in ask.cited_indexes(raw, len(chunks))]
    return AnswerOut(answer=ask.strip_labels(raw), citations=citations)
