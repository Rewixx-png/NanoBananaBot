"""Semantic intent and media-mode classifiers (Groq-first, OmniRoute fallback)."""

import logging
from typing import Awaitable, Callable, Optional

from config import (
    AGENT_CLASSIFY_MAX_TOKENS,
    AGENT_CLASSIFY_TIMEOUT,
    GROQ_CLASSIFIER_MODEL,
    OMNIROUTE_AGENT_MODEL,
)
from services.omniroute_service import omniroute_text as _default_omniroute_text

logger = logging.getLogger(__name__)

_INTENT_CLASSIFY_SYSTEM = (
    "You decide semantically whether a Telegram message requires AI agent tools or media/file actions.\n\n"
    "Answer TRUE when the user's intent requires:\n"
    "- Running code, shell commands, calculations, browser automation, or server operations\n"
    "- Searching the internet, checking fresh facts, news, prices, weather, links, or social media profiles\n"
    "- Creating, editing, converting, packing, or sending files/code/HTML/archives/documents\n"
    "- Finding, downloading, generating, or editing images, videos, audio, voice, charts, or QR codes\n"
    "- Performing Telegram chat actions (polls, reactions, avatar changes, moderation, etc.)\n"
    "- Continuing a previous search, investigation, or file task\n\n"
    "Answer FALSE when the user only wants casual chat, banter, greeting, or a direct text answer from knowledge.\n\n"
    "Reply with ONLY one word: true or false"
)

_MEDIA_MODE_CLASSIFY_SYSTEM = (
    "The user attached an image or video file to a Telegram message. Decide what they want done with it.\n\n"
    "Answer VISION when the user only wants to look at, describe, explain, read text from, translate text on, "
    "identify, rate, or answer questions about the attached image/video.\n\n"
    "Answer AGENT when the user wants to perform an action or tool operation on or using the file: "
    "edit, crop, resize, convert format, extract frames/audio, apply filters, compress, archive/zip, "
    "send back as a file/document/sticker/gif, set as chat/bot avatar, run Python/ffmpeg on it, "
    "or do web search / multi-step work.\n\n"
    "Reply with ONLY one word: vision or agent"
)


async def fast_classify_text(
    prompt: str,
    system: str,
    *,
    allow_omniroute_fallback: bool = True,
    omniroute_text_fn: Optional[Callable[..., Awaitable[str]]] = None,
) -> Optional[str]:
    """Run tiny 1-word classification on Groq first (~0.2s), falling back to OmniRoute."""
    try:
        from services.groq_service import generate_text_with_groq
        groq_out = await generate_text_with_groq(
            prompt,
            system_prompt=system,
            temperature=0.0,
            max_tokens=24,
            model=GROQ_CLASSIFIER_MODEL,
            reasoning_effort="low",
            timeout=10,
        )
        if groq_out:
            return groq_out.strip()
    except Exception as error:
        logger.debug("Fast Groq classifier unavailable: %s: %s", type(error).__name__, error)

    if not allow_omniroute_fallback:
        return None

    fallback_fn = omniroute_text_fn or _default_omniroute_text
    return await fallback_fn(
        prompt=prompt,
        system_prompt=system,
        model=OMNIROUTE_AGENT_MODEL,
        max_tokens=AGENT_CLASSIFY_MAX_TOKENS,
        timeout=AGENT_CLASSIFY_TIMEOUT,
    )


async def classify_agent_intent_fast(
    prompt: str,
    *,
    omniroute_text_fn: Optional[Callable[..., Awaitable[str]]] = None,
) -> Optional[bool]:
    """Groq-only semantic intent check for casual-chat routing; returns None if Groq is unavailable."""
    try:
        text = await fast_classify_text(
            prompt[:800],
            _INTENT_CLASSIFY_SYSTEM,
            allow_omniroute_fallback=False,
            omniroute_text_fn=omniroute_text_fn,
        )
    except Exception as error:
        logger.debug("Fast intent check failed: %s: %s", type(error).__name__, error)
        return None
    if not text:
        return None
    low = text.strip().lower()
    if low.startswith("true"):
        return True
    if low.startswith("false"):
        return False
    return None


async def classify_agent_intent(
    prompt: str,
    *,
    omniroute_text_fn: Optional[Callable[..., Awaitable[str]]] = None,
) -> bool:
    """Semantically decide whether a request needs agent tools (Groq-first, OmniRoute fallback)."""
    try:
        text = await fast_classify_text(
            prompt[:800],
            _INTENT_CLASSIFY_SYSTEM,
            allow_omniroute_fallback=True,
            omniroute_text_fn=omniroute_text_fn,
        )
        if not text:
            return False
    except Exception as error:
        logger.warning("Agent intent classification failed: %s: %s", type(error).__name__, error)
        return False
    return text.strip().lower().startswith("true")


async def classify_media_mode(
    prompt: str,
    filename: str = "",
    *,
    omniroute_text_fn: Optional[Callable[..., Awaitable[str]]] = None,
) -> str:
    """Classify an attached image/video request as 'vision' or 'agent'."""
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        return "vision"
    user_msg = f"Filename: {filename or 'media'}\nUser request: {clean_prompt[:800]}"
    try:
        text = await fast_classify_text(
            user_msg,
            _MEDIA_MODE_CLASSIFY_SYSTEM,
            allow_omniroute_fallback=True,
            omniroute_text_fn=omniroute_text_fn,
        )
        if text and text.strip().lower().startswith("agent"):
            return "agent"
    except Exception as error:
        logger.warning("Media mode classification failed: %s: %s", type(error).__name__, error)
    return "vision"
