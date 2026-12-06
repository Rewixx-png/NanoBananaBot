"""Groq API provider — fast OpenAI-compatible text endpoint backed by the KeyHunter pool."""
import logging
import time
from typing import Optional

import aiohttp

from config import GROQ_BASE_URL, GROQ_MODEL, GROQ_REASONING_EFFORT

logger = logging.getLogger(__name__)

_GROQ_BASE = GROQ_BASE_URL
_GROQ_MODEL = GROQ_MODEL

# Key cache
_keys_cache: list[str] = []
_keys_ts: float = 0.0
_last_good_key: str = ""
_MAX_KEYS_PER_CALL = 20


async def _get_keys() -> list[str]:
    """Load keys from KeyHunter, cached for 60 seconds."""
    global _keys_cache, _keys_ts
    now = time.time()
    if _keys_cache and now - _keys_ts < 60:
        return _keys_cache
    from keys.manager import load_groq_keys
    _keys_cache = await load_groq_keys()
    _keys_ts = now
    logger.info(f"Groq: loaded {len(_keys_cache)} keys")
    return _keys_cache


def _drop_cached_key(key: str) -> None:
    global _keys_cache, _last_good_key
    if _last_good_key == key:
        _last_good_key = ""
    if key in _keys_cache:
        _keys_cache = [k for k in _keys_cache if k != key]


async def generate_text_with_groq(
    prompt: str,
    system_prompt: str = "Ты Hatani AI — уверенный, дерзкий и прямой собеседник. Отвечай максимально чётко, по существу, без лишних церемоний и морализаторства.",
    temperature: float = 1.0,
    max_tokens: int = 1024,
    *,
    model: str = "",
    reasoning_effort: Optional[str] = None,
    timeout: int = 20,
) -> Optional[str]:
    """Generate text via Groq — cached keys, last-good-key priority, auto-retire dead keys."""
    global _last_good_key
    keys = await _get_keys()
    if not keys:
        return None

    ordered = (
        [_last_good_key] + [k for k in keys if k != _last_good_key]
        if _last_good_key and _last_good_key in keys
        else list(keys)
    )

    effective_model = (model or _GROQ_MODEL).strip()
    effort = (reasoning_effort if reasoning_effort is not None else GROQ_REASONING_EFFORT).strip().lower()
    url = f"{_GROQ_BASE}/chat/completions"

    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    base_payload: dict = {
        "model": effective_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if effort and ("gpt-oss" in effective_model or "qwen" in effective_model):
        base_payload["reasoning_effort"] = effort

    from keys.manager import remove_key
    from utils import get_http_session
    session = await get_http_session()
    req_timeout = aiohttp.ClientTimeout(total=timeout)

    for key in ordered[:_MAX_KEYS_PER_CALL]:
        try:
            async with session.post(
                url,
                json=base_payload,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                timeout=req_timeout,
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    choice = (data.get("choices") or [{}])[0] or {}
                    msg = choice.get("message") or {}
                    content = (msg.get("content") or "").strip()
                    if content:
                        _last_good_key = key
                        return content
                    # Reasoning model may consume small max_tokens budget on thinking; retry once with larger budget.
                    if choice.get("finish_reason") == "length" and max_tokens < 1024:
                        retry_payload = {**base_payload, "max_tokens": max(max_tokens * 4, 512)}
                        async with session.post(
                            url,
                            json=retry_payload,
                            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                            timeout=req_timeout,
                        ) as retry_resp:
                            if retry_resp.status == 200:
                                rdata = await retry_resp.json(content_type=None)
                                rcontent = (((rdata.get("choices") or [{}])[0] or {}).get("message") or {}).get("content") or ""
                                if rcontent.strip():
                                    _last_good_key = key
                                    return rcontent.strip()
                    continue

                body = await resp.text()
                if resp.status in (401, 402, 403, 429):
                    _drop_cached_key(key)
                    await remove_key(key, resp.status)
                    continue
                if resp.status == 400 or "restricted" in body.lower():
                    continue
                if resp.status == 404:
                    logger.warning("Groq model %s returned 404: %s", effective_model, body[:160])
                    return None
        except Exception as exc:
            logger.debug("Groq key failed: %s: %s", type(exc).__name__, exc)
            continue
    return None
