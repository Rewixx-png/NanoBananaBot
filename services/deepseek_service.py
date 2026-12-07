"""
DeepSeek V4 text generation — OpenAI-compatible API wrapper.
Replaces Gemini for all text generation: chat, agent, dual bot, bull roast.
"""
import logging
import json
import time
from typing import Optional

import aiohttp

from config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_CNY_TO_USD,
    DEEPSEEK_KEY_COOLDOWN,
    DEEPSEEK_MIN_BALANCE_USD,
    DEEPSEEK_MODEL,
)

logger = logging.getLogger(__name__)

DEEPSEEK_BASE = DEEPSEEK_BASE_URL
_dead_until: dict[str, float] = {}
_COOLDOWN = DEEPSEEK_KEY_COOLDOWN


async def load_deepseek_keys() -> list[str]:
    """Load API keys for the configured text endpoint (explicit env key or KeyHunter DeepSeek pool)."""
    import aiosqlite, re, os as _os
    from urllib.parse import urlparse
    from config import KEYHUNTER_DB
    now = time.time()

    env_key = _os.getenv("DEEPSEEK_API_KEY", DEEPSEEK_API_KEY).strip()
    base_host = (urlparse(DEEPSEEK_BASE).hostname or "").lower()
    is_official_deepseek = base_host == "api.deepseek.com"

    # For custom OpenAI-compatible gateways/providers, prefer the explicit .env key
    # directly so official api.deepseek.com keys from KeyHunter are not sent to the wrong host.
    if env_key and not is_official_deepseek:
        if env_key not in _dead_until or now >= _dead_until[env_key]:
            return [env_key]
        return []

    keys = []
    if _os.path.exists(KEYHUNTER_DB):
        async with aiosqlite.connect(KEYHUNTER_DB, timeout=3) as db:
            async with db.execute(
                "SELECT key, info FROM keys WHERE service='DeepSeek' AND is_live=1"
            ) as cur:
                rows = await cur.fetchall()
        for key, info in rows:
            if key in _dead_until and now < _dead_until[key]:
                continue
            # Parse balance: currency code + number (e.g. "USD 5.70", "CNY 53.97")
            m = re.search(r'(USD|CNY)\s*(-?[\d.]+)', info or '')
            if not m:
                continue
            currency, balance_str = m.group(1), m.group(2)
            try:
                balance = float(balance_str)
            except ValueError:
                continue  # skip inf/nan/non-numeric
            # Skip keys with low/no balance (minimum $0.50 USD)
            if 'no balance' in (info or '').lower() or balance <= 0:
                continue
            balance_usd = balance if currency == 'USD' else balance / DEEPSEEK_CNY_TO_USD
            if balance_usd < DEEPSEEK_MIN_BALANCE_USD:
                continue
            keys.append((balance_usd, key))
    else:
        logger.warning("KeyHunter DB not found at %s — falling back to DEEPSEEK_API_KEY", KEYHUNTER_DB)

    if keys:
        keys.sort(key=lambda x: x[0], reverse=True)
        logger.info(f"DeepSeek: loaded {len(keys)} keys from keyhunter (top balance: ${keys[0][0]:.2f})")
        return [k for _, k in keys]

    if env_key and (env_key not in _dead_until or now >= _dead_until[env_key]):
        return [env_key]
    return []

def _mark_dead(key: str):
    _dead_until[key] = time.time() + _COOLDOWN


_call_counter: int = 0


def _gemini_contents_to_openai_messages(contents: list) -> list[dict]:
    """Convert Gemini-format contents → OpenAI-format messages for DeepSeek."""
    global _call_counter
    messages = []
    for c in contents:
        role = c.get("role", "user")
        if role == "model":
            role = "assistant"
        parts = c.get("parts", [])
        text_parts = [p.get("text", "") for p in parts if "text" in p]
        fc_parts = [p.get("functionCall") for p in parts if "functionCall" in p]
        fr_parts = [p.get("functionResponse") for p in parts if "functionResponse" in p]

        if fc_parts:
            tool_calls = []
            for fc in fc_parts:
                _call_counter += 1
                tool_calls.append({
                    "id": str(_call_counter),
                    "type": "function",
                    "function": {"name": fc["name"], "arguments": json.dumps(fc.get("args", {}), ensure_ascii=False)},
                })
            messages.append({"role": "assistant", "content": None, "tool_calls": tool_calls})
        if fr_parts:
            # Find the last assistant message with tool_calls to match IDs
            call_ids = []
            for prev in reversed(messages):
                if prev.get("role") == "assistant" and prev.get("tool_calls"):
                    call_ids = [tc["id"] for tc in prev["tool_calls"]]
                    break
            for i, fr in enumerate(fr_parts):
                call_id = call_ids[i] if i < len(call_ids) else str(i)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": str(fr.get("response", {}).get("result", "")),
                })
        if not fc_parts and not fr_parts and text_parts:
            messages.append({"role": role, "content": "\n".join(text_parts)})
    return messages
def _gemini_tools_to_openai(tools: list) -> list[dict]:
    """Convert Gemini tools → OpenAI tools format (handles both flat and wrapped)."""
    result = []
    for t in tools:
        # Wrapped format: {"functionDeclarations": [...]}
        for fd in t.get("functionDeclarations", []):
            result.append({
                "type": "function",
                "function": {
                    "name": fd["name"],
                    "description": fd.get("description", ""),
                    "parameters": fd.get("parameters", {"type": "object", "properties": {}}),
                },
            })
        # Flat format: {"name": "...", "description": "...", "parameters": {...}}
        if "name" in t and "parameters" in t:
            result.append({
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("parameters", {"type": "object", "properties": {}}),
                },
            })
    return result

def _openai_response_to_gemini(data: dict) -> dict:
    """Convert OpenAI chat completion → Gemini-compatible response dict."""
    choice = data.get("choices", [{}])[0]
    msg = choice.get("message", {})
    finish = choice.get("finish_reason", "stop")

    # Tool calls?
    tool_calls = msg.get("tool_calls") or []
    if tool_calls:
        parts = []
        for tc in tool_calls:
            fn = tc.get("function", {})
            try:
                args = json.loads(fn.get("arguments", "{}"))
            except Exception:
                args = {}
            parts.append({"functionCall": {"name": fn.get("name", ""), "args": args}})
        return {"content": {"parts": parts, "role": "model"}, "_finish": finish}

    # Text response
    text = msg.get("content", "") or ""
    return {"content": {"parts": [{"text": text}], "role": "model"}, "_finish": finish}


async def deepseek_chat(
    messages: list[dict],
    system_prompt: str = "",
    model: str = DEEPSEEK_MODEL,
    temperature: float = 1.0,
    max_tokens: int = 800,
    thinking: bool = False,
    tools: list[dict] = None,
    timeout: int = 90,
) -> Optional[dict]:
    keys = await load_deepseek_keys()
    if not keys:
        return None
    url = f"{DEEPSEEK_BASE}/chat/completions"
    model_lower = (model or "").lower()
    is_deepseek_model = "deepseek" in model_lower
    is_fixed_temp_reasoning = "subq-savant" in model_lower
    effective_max_tokens = max(max_tokens, 1024) if is_fixed_temp_reasoning else max_tokens

    payload: dict = {"model": model, "messages": messages, "max_tokens": effective_max_tokens}
    if not (is_fixed_temp_reasoning and float(temperature) != 1.0):
        payload["temperature"] = temperature
    if system_prompt:
        payload["messages"] = [{"role": "system", "content": system_prompt}] + (list(messages) if messages else [])
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    if is_deepseek_model:
        if tools:
            payload["thinking"] = {"type": "disabled"}
        elif thinking and "v4" in model_lower:
            payload["thinking"] = {"type": "enabled"}
        else:
            # deepseek-v4-flash is a reasoning model: without explicit disabling,
            # thinking eats the max_tokens budget and content comes back empty.
            payload["thinking"] = {"type": "disabled"}

    for key in keys:
        req_payload = dict(payload)
        for attempt in range(2):
            try:
                from utils import get_http_session
                s = await get_http_session()
                async with s.post(
                    url,
                    json=req_payload,
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    timeout=aiohttp.ClientTimeout(total=timeout),
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        choice = (data.get("choices") or [{}])[0]
                        msg = choice.get("message") or {}
                        has_output = bool((msg.get("content") or "").strip() or msg.get("tool_calls"))
                        if (
                            not has_output
                            and choice.get("finish_reason") == "length"
                            and attempt == 0
                            and req_payload.get("max_tokens", 0) < 8192
                        ):
                            req_payload["max_tokens"] = min(max(req_payload.get("max_tokens", 1024) * 2, 4096), 16_384)
                            continue
                        return data
                    body = await resp.text()
                    if resp.status == 400 and "temperature" in body.lower() and "temperature" in req_payload and attempt == 0:
                        req_payload.pop("temperature", None)
                        continue
                    logger.warning(f"DeepSeek HTTP {resp.status}: {body[:200]}")
                    if resp.status in (429, 401, 402):
                        _mark_dead(key)
                    break
            except Exception as e:
                logger.warning(f"DeepSeek: {type(e).__name__}: {e}")
                break
    return None


async def deepseek_text(
    prompt: str,
    system_prompt: str = "",
    model: str = DEEPSEEK_MODEL,
    temperature: float = 1.0,
    max_tokens: int = 800,
    timeout: int = 90,
) -> Optional[str]:
    """Simple text generation — returns string or None."""
    messages = [{"role": "user", "content": prompt}]
    data = await deepseek_chat(
        messages=messages, system_prompt=system_prompt,
        model=model, temperature=temperature, max_tokens=max_tokens, timeout=timeout,
    )
    if data:
        content = (data.get("choices") or [{}])[0].get("message", {}).get("content")
        return content or ""
    return None


async def explain_generation_error(prompt: str, error_msg: str, image_bytes: bytes=None) -> str:
    # Fast-path: don't waste an API call explaining obvious rate-limit errors
    if error_msg and any(kw in error_msg.lower() for kw in (
        'все api ключи исчерпали лимит', 'все ключи проебаны', 'нет ключей',
        'rate limit', 'quota exceeded', '429', 'resource has been exhausted',
    )):
        return 'Ключи перегружены — слишком много запросов. Подожди минуту и попробуй снова.'
    user_text = (
        f"Пользователь пытался сгенерировать {('видео' if image_bytes else 'картинку')}.\n"
        f"Промпт: {prompt or '<без текста>'}\n"
        f"Ошибка API: {error_msg[:400]}\n"
        f"{('К фото прикреплено изображение — причина бана может быть в нём.' if image_bytes else '')}\n"
        f"Объясни ОЧЕНЬ коротко и агрессивно (1-2 предложения) почему получил бан. "
        f"Если причина в фото — укажи что именно на нём нарушает правила. "
        f"Если в промпте — скажи на что триггернуло."
    )
    result = await deepseek_text(
        user_text, system_prompt='',
        model=DEEPSEEK_MODEL, temperature=0.5, max_tokens=200, timeout=25,
    )
    return (result or '').strip()
