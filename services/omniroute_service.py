"""OmniRoute OpenAI-compatible gateway client for Agent orchestration and Vision.

Uses OMNIROUTE_BASE_URL, OMNIROUTE_API_KEY, OMNIROUTE_AGENT_MODEL, and
OMNIROUTE_VISION_MODEL from config.py (loaded from .env).
"""

import asyncio
import base64
import json
import logging
import os
import shutil
import tempfile
from typing import Any, Optional

import aiohttp

from config import (
    AGY_DIRECT_MODE,
    OMNIROUTE_AGENT_MODEL,
    OMNIROUTE_API_KEY,
    OMNIROUTE_APP_TITLE,
    OMNIROUTE_BASE_URL,
    OMNIROUTE_TIMEOUT,
    OMNIROUTE_VISION_MODEL,
    PHOTO_ANALYSIS_MAX_TOKENS,
    PHOTO_ANALYSIS_TIMEOUT,
    VIDEO_VISION_MAX_FRAMES,
)
from services.agy_cli_service import agy_chat, is_agy_cli_available
from shared_types import _guess_image_mime

logger = logging.getLogger(__name__)

_call_counter: int = 0


def is_omniroute_configured() -> bool:
    """Return True when direct Antigravity CLI or OmniRoute HTTP gateway is configured."""
    if AGY_DIRECT_MODE and is_agy_cli_available():
        return True
    return bool(OMNIROUTE_BASE_URL and OMNIROUTE_API_KEY)


def _omniroute_headers() -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {OMNIROUTE_API_KEY}",
        "Content-Type": "application/json",
    }
    if OMNIROUTE_APP_TITLE:
        headers["X-Title"] = OMNIROUTE_APP_TITLE
    return headers


def gemini_contents_to_openai_messages(contents: list) -> list[dict]:
    """Convert internal Gemini-style agent contents into OpenAI chat messages."""
    global _call_counter
    messages: list[dict] = []
    for content in contents:
        role = content.get("role", "user")
        if role == "model":
            role = "assistant"
        parts = content.get("parts", [])
        text_parts = [p.get("text", "") for p in parts if "text" in p and p.get("text")]
        fc_parts = [p.get("functionCall") for p in parts if "functionCall" in p]
        fr_parts = [p.get("functionResponse") for p in parts if "functionResponse" in p]

        if fc_parts:
            tool_calls = []
            for fc in fc_parts:
                _call_counter += 1
                tool_calls.append({
                    "id": f"call_{_call_counter}",
                    "type": "function",
                    "function": {
                        "name": fc["name"],
                        "arguments": json.dumps(fc.get("args", {}), ensure_ascii=False),
                    },
                })
            messages.append({
                "role": "assistant",
                "content": "\n".join(text_parts) if text_parts else None,
                "tool_calls": tool_calls,
            })
        if fr_parts:
            call_ids: list[str] = []
            for prev in reversed(messages):
                if prev.get("role") == "assistant" and prev.get("tool_calls"):
                    call_ids = [tc["id"] for tc in prev["tool_calls"]]
                    break
            for idx, fr in enumerate(fr_parts):
                call_id = call_ids[idx] if idx < len(call_ids) else f"call_{idx}"
                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": str(fr.get("response", {}).get("result", "")),
                })
        if not fc_parts and not fr_parts and text_parts:
            messages.append({"role": role, "content": "\n".join(text_parts)})
    return messages


def gemini_tools_to_openai(tools: list) -> list[dict]:
    """Convert tool declarations (flat or wrapped) into OpenAI tool definitions."""
    result: list[dict] = []
    for tool in tools:
        for fd in tool.get("functionDeclarations", []):
            result.append({
                "type": "function",
                "function": {
                    "name": fd["name"],
                    "description": fd.get("description", ""),
                    "parameters": fd.get("parameters", {"type": "object", "properties": {}}),
                },
            })
        if "name" in tool and "parameters" in tool:
            result.append({
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool.get("parameters", {"type": "object", "properties": {}}),
                },
            })
    return result


def openai_response_to_gemini(data: dict) -> dict:
    """Convert OpenAI chat completion JSON into the agent loop's internal candidate format."""
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    finish = choice.get("finish_reason", "stop")

    tool_calls = msg.get("tool_calls") or []
    if tool_calls:
        parts = []
        for tc in tool_calls:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments", "{}")
            if isinstance(raw_args, dict):
                args = raw_args
            else:
                try:
                    args = json.loads(raw_args or "{}")
                except Exception:
                    args = {}
            parts.append({"functionCall": {"name": fn.get("name", ""), "args": args}})
        return {"content": {"parts": parts, "role": "model"}, "_finish": finish}

    content = msg.get("content", "") or ""
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return {"content": {"parts": [{"text": content}], "role": "model"}, "_finish": finish}


def _extract_response_text(data: dict, model: str) -> str:
    content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    content = (content or "").strip()
    if not content:
        raise RuntimeError(f"OmniRoute {model}: успешный ответ не содержит текста")
    return content


async def fetch_omniroute_models(timeout: int = 20) -> list[dict[str, Any]]:
    """Query GET /models on the configured OmniRoute gateway."""
    if not is_omniroute_configured():
        return []
    from utils import get_http_session
    session = await get_http_session()
    try:
        async with session.get(
            f"{OMNIROUTE_BASE_URL}/models",
            headers=_omniroute_headers(),
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            if resp.status == 200:
                data = await resp.json(content_type=None)
                items = data.get("data", []) if isinstance(data, dict) else []
                return [item for item in items if isinstance(item, dict) and item.get("id")]
            logger.warning("OmniRoute /models HTTP %s", resp.status)
    except Exception as exc:
        logger.warning("OmniRoute /models failed: %s: %s", type(exc).__name__, exc)
    return []


def _extract_stream_tool_preview(tool_calls_by_idx: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Extract live tool name and partial arguments from an in-flight SSE tool_calls buffer."""
    if not tool_calls_by_idx:
        return {}
    first = tool_calls_by_idx[min(tool_calls_by_idx)]
    fn = first.get("function") or {}
    name = str(fn.get("name") or "").strip()
    raw_args = str(fn.get("arguments") or "")
    parsed_args: dict[str, Any] = {}
    if raw_args:
        try:
            obj = json.loads(raw_args)
            if isinstance(obj, dict):
                parsed_args = obj
        except Exception:
            for field in (
                "filename", "path", "query", "url", "command",
                "prompt", "target_language", "expression", "code", "text",
            ):
                marker = f'"{field}"'
                pos = raw_args.find(marker)
                if pos == -1:
                    continue
                colon = raw_args.find(":", pos + len(marker))
                if colon == -1:
                    continue
                q_start = raw_args.find('"', colon + 1)
                if q_start == -1:
                    continue
                val_chars: list[str] = []
                escaped = False
                for ch in raw_args[q_start + 1 : q_start + 160]:
                    if escaped:
                        val_chars.append(" " if ch in ("n", "r", "t") else ch)
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == '"':
                        break
                    else:
                        val_chars.append(ch)
                if val_chars:
                    parsed_args[field] = "".join(val_chars)
    return {
        "tool_name": name,
        "tool_args": parsed_args,
        "args_chars": len(raw_args),
    }


async def _collect_sse_completion(
    resp: aiohttp.ClientResponse,
    progress_cb: Optional[Any] = None,
    *,
    first_data_timeout: Optional[float] = None,
    idle_data_timeout: Optional[float] = None,
) -> dict:
    """Aggregate an OpenAI-compatible SSE stream into a standard chat completion dict.

    ``first_data_timeout`` bounds waiting for the first real ``data:`` event with
    choices (ignoring SSE comments like ``: keepalive`` so stalled relays fail fast).
    """
    import time as _time

    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_calls_by_idx: dict[int, dict[str, Any]] = {}
    finish_reason: Optional[str] = None
    buffer = ""
    content_chars = 0
    reasoning_chars = 0
    got_data = False
    last_data_ts = _time.monotonic()

    async def _emit_progress() -> None:
        if not progress_cb:
            return
        info: dict[str, Any] = {
            "reasoning_chars": reasoning_chars,
            "reasoning_tail": "".join(reasoning_parts)[-240:].strip(),
            "content_chars": content_chars,
            "content_tail": "".join(content_parts)[-180:].strip(),
        }
        info.update(_extract_stream_tool_preview(tool_calls_by_idx))
        try:
            res = progress_cb(info)
            if asyncio.iscoroutine(res):
                await res
        except Exception:
            pass

    stream_done = False
    stream_iter = resp.content.iter_any().__aiter__()
    while True:
        active_limit = idle_data_timeout if got_data else first_data_timeout
        if active_limit is not None:
            remaining = active_limit - (_time.monotonic() - last_data_ts)
            if remaining <= 0:
                raise asyncio.TimeoutError("SSE stream stalled without data events")
            try:
                raw_chunk = await asyncio.wait_for(stream_iter.__anext__(), timeout=remaining)
            except StopAsyncIteration:
                break
        else:
            try:
                raw_chunk = await stream_iter.__anext__()
            except StopAsyncIteration:
                break
        if not raw_chunk:
            continue
        buffer += raw_chunk.decode("utf-8", errors="replace")
        updated = False
        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            line = line.strip()
            if not line or not line.startswith("data:"):
                continue
            payload_str = line[5:].strip()
            if not payload_str:
                continue
            if payload_str == "[DONE]":
                stream_done = True
                break
            try:
                chunk = json.loads(payload_str)
            except Exception:
                continue
            choices = chunk.get("choices") or []
            if not choices:
                continue
            got_data = True
            last_data_ts = _time.monotonic()
            choice = choices[0] or {}
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]
            delta = choice.get("delta") or {}
            delta_reasoning = (
                delta.get("reasoning_content")
                or delta.get("reasoning")
                or delta.get("thought")
            )
            if isinstance(delta_reasoning, str) and delta_reasoning:
                reasoning_parts.append(delta_reasoning)
                reasoning_chars += len(delta_reasoning)
                if len(reasoning_parts) > 24:
                    reasoning_parts = ["".join(reasoning_parts)[-400:]]
                updated = True
            delta_content = delta.get("content")
            if isinstance(delta_content, str) and delta_content:
                content_parts.append(delta_content)
                content_chars += len(delta_content)
                updated = True
            elif isinstance(delta_content, list):
                for part in delta_content:
                    if isinstance(part, dict) and part.get("text"):
                        txt = str(part["text"])
                        content_parts.append(txt)
                        content_chars += len(txt)
                        updated = True
            for tc in delta.get("tool_calls") or []:
                idx = int(tc.get("index", 0) or 0)
                entry = tool_calls_by_idx.setdefault(
                    idx,
                    {
                        "id": tc.get("id") or f"call_stream_{idx}",
                        "type": tc.get("type") or "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                if tc.get("id"):
                    entry["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    entry["function"]["name"] += str(fn["name"])
                    updated = True
                if fn.get("arguments"):
                    entry["function"]["arguments"] += str(fn["arguments"])
                    updated = True
        if updated:
            await _emit_progress()
        if stream_done:
            break

    content_text = "".join(content_parts)
    ordered_calls = [tool_calls_by_idx[idx] for idx in sorted(tool_calls_by_idx)]
    if not content_text and not ordered_calls:
        if finish_reason == "length":
            return {
                "choices": [{
                    "index": 0,
                    "finish_reason": "length",
                    "message": {"role": "assistant", "content": ""},
                }]
            }
        return {"choices": []}

    message: dict[str, Any] = {
        "role": "assistant",
        "content": content_text or None,
    }
    if ordered_calls:
        message["tool_calls"] = ordered_calls
    return {
        "choices": [{
            "index": 0,
            "finish_reason": finish_reason or ("tool_calls" if ordered_calls else "stop"),
            "message": message,
        }]
    }


async def omniroute_chat(
    messages: list[dict],
    system_prompt: str = "",
    model: str = "",
    max_tokens: int = 4000,
    tools: Optional[list[dict]] = None,
    temperature: Optional[float] = None,
    timeout: Optional[int] = None,
    retries: int = 2,
    progress_cb: Optional[Any] = None,
    stream: bool = False,
    conversation_id: str = "",
) -> dict:
    """Send an OpenAI-compatible chat completion request via direct Antigravity CLI or OmniRoute."""
    if AGY_DIRECT_MODE and is_agy_cli_available():
        agy_kwargs: dict[str, Any] = {
            "messages": messages,
            "system_prompt": system_prompt,
            "model": model,
            "tools": tools,
            "timeout": timeout,
            "progress_cb": progress_cb,
        }
        if conversation_id:
            agy_kwargs["conversation_id"] = conversation_id
        return await agy_chat(**agy_kwargs)

    if not OMNIROUTE_BASE_URL:
        raise RuntimeError("OmniRoute: OMNIROUTE_BASE_URL не задан в .env")
    if not OMNIROUTE_API_KEY:
        raise RuntimeError("OmniRoute: OMNIROUTE_API_KEY не задан в .env")

    effective_model = (model or OMNIROUTE_AGENT_MODEL).strip()
    effective_timeout = timeout if timeout is not None else OMNIROUTE_TIMEOUT
    request_messages = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + list(messages)

    base_payload: dict[str, Any] = {
        "model": effective_model,
        "messages": request_messages,
        "max_tokens": max_tokens,
        "stream": False,
    }
    omit_temp = (
        "subq-savant" in effective_model.lower()
        and temperature is not None
        and float(temperature) != 1.0
    )
    if temperature is not None and not omit_temp:
        base_payload["temperature"] = temperature
    if tools:
        base_payload["tools"] = tools
        base_payload["tool_choice"] = "auto"

    import time as _time

    from utils import get_http_session
    session = await get_http_session()
    url = f"{OMNIROUTE_BASE_URL}/chat/completions"
    base_headers = _omniroute_headers()
    last_error = "provider returned no response"
    is_subq_savant = "subq-savant" in effective_model.lower()
    use_stream = bool(stream or progress_cb is not None)
    current_max_tokens = max_tokens
    total_attempts = max(1, retries + 1)

    for attempt in range(total_attempts):
        payload = {**base_payload, "max_tokens": current_max_tokens, "stream": use_stream}
        headers = {**base_headers, "Connection": "close"} if attempt > 0 else base_headers
        # For subq-savant relays that periodically stall behind `: keepalive` pings,
        # bound time-to-first-data on early attempts so we quickly re-route to a healthy worker
        # while still allowing long generations once tokens begin flowing.
        is_last_attempt = attempt >= total_attempts - 1
        ttft_limit: Optional[float] = None
        attempt_total = effective_timeout
        if is_subq_savant and effective_timeout >= 45:
            if use_stream:
                ttft_limit = float(min(effective_timeout, 55 if is_last_attempt else 32))
            elif not is_last_attempt:
                attempt_total = min(effective_timeout, 35)
        req_timeout = aiohttp.ClientTimeout(
            total=attempt_total,
            connect=min(15, attempt_total),
            sock_read=min(attempt_total, 45) if use_stream else None,
        )
        attempt_started = _time.monotonic()
        try:
            async with session.post(url, json=payload, headers=headers, timeout=req_timeout) as resp:
                if resp.status == 200:
                    if use_stream:
                        rem_ttft = (
                            max(1.0, ttft_limit - (_time.monotonic() - attempt_started))
                            if ttft_limit is not None
                            else None
                        )
                        data = await _collect_sse_completion(
                            resp,
                            progress_cb=progress_cb,
                            first_data_timeout=rem_ttft,
                            idle_data_timeout=min(float(effective_timeout), 45.0) if is_subq_savant else None,
                        )
                    else:
                        data = await resp.json(content_type=None)
                    choices = data.get("choices") or []
                    if choices:
                        first_choice = choices[0] or {}
                        msg = first_choice.get("message") or {}
                        has_output = bool((msg.get("content") or "").strip() or msg.get("tool_calls"))
                        if not has_output and first_choice.get("finish_reason") == "length" and attempt < total_attempts - 1:
                            current_max_tokens = min(max(current_max_tokens * 2, 16_384), 65_536)
                            last_error = "ответ обрезан по лимиту токенов (finish=length)"
                            logger.warning(
                                "OmniRoute %s attempt %d/%d (stream=%s) hit length without output; retrying with max_tokens=%d",
                                effective_model, attempt + 1, total_attempts, use_stream, current_max_tokens,
                            )
                            continue
                        return data
                    last_error = "успешный ответ не содержит choices"
                    logger.warning(
                        "OmniRoute %s attempt %d/%d (stream=%s) failed: %s",
                        effective_model, attempt + 1, total_attempts, use_stream, last_error,
                    )
                    use_stream = not use_stream
                else:
                    body = await resp.text()
                    last_error = f"HTTP {resp.status}: {body[:500]}"
                    logger.warning(
                        "OmniRoute %s attempt %d/%d (stream=%s) failed: %s",
                        effective_model, attempt + 1, total_attempts, use_stream, last_error,
                    )
                    if (
                        resp.status == 400
                        and "temperature" in body.lower()
                        and "temperature" in base_payload
                        and attempt < total_attempts - 1
                    ):
                        base_payload.pop("temperature", None)
                        continue
                    if resp.status in (400, 401, 403, 404):
                        break
                    if resp.status == 502 or "upstream_empty_response" in body or "empty_choices" in body:
                        # OmniRoute nonstream buffering can drop Antigravity chunks as 502 empty_choices;
                        # flip to SSE streaming on retry to receive deltas directly.
                        use_stream = True
        except asyncio.TimeoutError:
            elapsed_s = int(round(_time.monotonic() - attempt_started))
            last_error = f"таймаут после {elapsed_s or attempt_total} секунд"
            logger.warning(
                "OmniRoute %s attempt %d/%d (stream=%s) timed out after %ds",
                effective_model, attempt + 1, total_attempts, use_stream, elapsed_s or attempt_total,
            )
            if use_stream and not is_subq_savant:
                use_stream = False
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "OmniRoute %s attempt %d/%d (stream=%s) error: %s",
                effective_model, attempt + 1, total_attempts, use_stream, last_error,
            )

        if attempt < total_attempts - 1:
            await asyncio.sleep(min(1.5 * (attempt + 1), 3))

    raise RuntimeError(f"OmniRoute {effective_model}: {last_error}")


async def omniroute_text(
    prompt: str,
    system_prompt: str = "",
    model: str = "",
    max_tokens: int = 1000,
    temperature: Optional[float] = None,
    timeout: Optional[int] = None,
) -> str:
    """Generate plain text through OmniRoute."""
    effective_model = (model or OMNIROUTE_AGENT_MODEL).strip()
    data = await omniroute_chat(
        messages=[{"role": "user", "content": prompt}],
        system_prompt=system_prompt,
        model=effective_model,
        max_tokens=max_tokens,
        temperature=temperature,
        timeout=timeout,
    )
    try:
        return _extract_response_text(data, effective_model)
    except RuntimeError:
        choice = (data.get("choices") or [{}])[0]
        if choice.get("finish_reason") == "length" and max_tokens < 4096:
            retry_tokens = min(max(max_tokens * 2, 1024), 4096)
            data = await omniroute_chat(
                messages=[{"role": "user", "content": prompt}],
                system_prompt=system_prompt,
                model=effective_model,
                max_tokens=retry_tokens,
                temperature=temperature,
                timeout=timeout,
            )
            return _extract_response_text(data, effective_model)
        raise


async def analyze_images_with_omniroute(
    images_bytes: list[bytes],
    prompt: str = "",
    model: str = "",
    system_prompt: str = "",
    max_tokens: Optional[int] = None,
    timeout: Optional[int] = None,
) -> str:
    """Analyze one or more local images through the configured OmniRoute vision model."""
    valid_images = [img for img in images_bytes if img]
    if not valid_images:
        raise ValueError("OmniRoute vision: не передано ни одного изображения")

    effective_model = (model or OMNIROUTE_VISION_MODEL).strip()
    content: list[dict[str, Any]] = [
        {"type": "text", "text": prompt or "Что на этом фото? Опиши подробно."}
    ]
    for img in valid_images:
        mime = _guess_image_mime(img)
        b64 = base64.b64encode(img).decode("ascii")
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{b64}"},
        })

    data = await omniroute_chat(
        messages=[{"role": "user", "content": content}],
        system_prompt=system_prompt,
        model=effective_model,
        max_tokens=max_tokens if max_tokens is not None else PHOTO_ANALYSIS_MAX_TOKENS,
        timeout=timeout if timeout is not None else PHOTO_ANALYSIS_TIMEOUT,
    )
    return _extract_response_text(data, effective_model)


async def analyze_image_with_omniroute(
    image_bytes: bytes,
    prompt: str = "",
    model: str = "",
    system_prompt: str = "",
    max_tokens: Optional[int] = None,
    timeout: Optional[int] = None,
) -> str:
    """Analyze a single local image through the configured OmniRoute vision model."""
    return await analyze_images_with_omniroute(
        [image_bytes],
        prompt=prompt,
        model=model,
        system_prompt=system_prompt,
        max_tokens=max_tokens,
        timeout=timeout,
    )


def _build_video_contact_sheet(frames: list[bytes], duration: float = 0.0, tile_max: int = 480) -> Optional[bytes]:
    """Composite multiple video frames into a single timestamped 2xN JPEG grid to cut vision tokens."""
    if len(frames) < 2:
        return None
    try:
        import io
        import math
        from PIL import Image, ImageDraw

        decoded: list[Image.Image] = []
        for raw in frames:
            with Image.open(io.BytesIO(raw)) as im:
                im_rgb = im.convert("RGB")
                im_rgb.thumbnail((tile_max, tile_max), Image.Resampling.LANCZOS)
                decoded.append(im_rgb)
        if len(decoded) < 2:
            return None

        cols = 2
        rows = math.ceil(len(decoded) / cols)
        cell_w = max(im.width for im in decoded)
        cell_h = max(im.height for im in decoded)
        pad = 4
        canvas = Image.new("RGB", (cols * cell_w + (cols + 1) * pad, rows * cell_h + (rows + 1) * pad), (18, 18, 18))
        draw = ImageDraw.Draw(canvas)
        step = (duration / max(1, len(decoded))) if duration > 0 else 0.0

        for idx, im in enumerate(decoded):
            r, c = divmod(idx, cols)
            x = pad + c * (cell_w + pad) + (cell_w - im.width) // 2
            y = pad + r * (cell_h + pad) + (cell_h - im.height) // 2
            canvas.paste(im, (x, y))
            label = f"#{idx + 1}"
            if step > 0:
                sec = int(round(idx * step))
                label = f"#{idx + 1} {sec // 60}:{sec % 60:02d}"
            draw.rectangle((x + 4, y + 4, x + 8 + len(label) * 7, y + 20), fill=(0, 0, 0))
            draw.text((x + 7, y + 6), label, fill=(255, 255, 255))

        out = io.BytesIO()
        canvas.save(out, format="JPEG", quality=80, optimize=True)
        return out.getvalue()
    except Exception:
        return None


async def extract_video_frames(video_bytes: bytes, max_frames: int = VIDEO_VISION_MAX_FRAMES) -> list[bytes]:
    """Extract evenly-spaced JPEG frames from video bytes via ffmpeg."""
    from utils import run_ffmpeg

    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
        f.write(video_bytes)
        in_path = f.name

    out_dir = tempfile.mkdtemp(prefix="omni_frames_")
    try:
        try:
            _, stdout, _ = await run_ffmpeg(
                [
                    "ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "csv=p=0", in_path,
                ],
                timeout=10,
            )
            duration = float(stdout.strip()) if stdout.strip() else 10.0
        except Exception:
            duration = 10.0

        interval = max(1.0, duration / max(1, max_frames))
        frame_paths: list[str] = []
        for idx in range(max_frames):
            ts = idx * interval
            out_path = os.path.join(out_dir, f"frame_{idx:03d}.jpg")
            try:
                await run_ffmpeg(
                    [
                        "ffmpeg", "-y", "-ss", str(ts), "-i", in_path,
                        "-vframes", "1", "-vf", "scale='min(768,iw)':-2", "-q:v", "4", out_path,
                    ],
                    timeout=15,
                )
            except Exception:
                pass
            if os.path.exists(out_path) and os.path.getsize(out_path) > 100:
                frame_paths.append(out_path)

        frames: list[bytes] = []
        for fp in frame_paths[:max_frames]:
            with open(fp, "rb") as fh:
                frames.append(fh.read())
        return frames
    finally:
        if os.path.exists(in_path):
            os.unlink(in_path)
        shutil.rmtree(out_dir, ignore_errors=True)


async def analyze_video_with_omniroute(
    video_bytes: bytes,
    prompt: str = "Проанализируй эти кадры видео. Что на них происходит? Опиши сюжет, действия, ключевые детали.",
    max_frames: int = VIDEO_VISION_MAX_FRAMES,
) -> str:
    """Extract frames from video and analyze them through OmniRoute Vision (as 1 contact sheet when possible)."""
    frames = await extract_video_frames(video_bytes, max_frames=max_frames)
    if not frames:
        return "Не удалось извлечь кадры из видео."
    sheet = _build_video_contact_sheet(frames)
    if sheet:
        grid_prompt = (
            f"На изображении раскадровка видео ({len(frames)} кадров по порядку слева направо, сверху вниз). "
            f"{prompt}"
        )
        return await analyze_images_with_omniroute(
            [sheet],
            prompt=grid_prompt,
            max_tokens=PHOTO_ANALYSIS_MAX_TOKENS,
            timeout=PHOTO_ANALYSIS_TIMEOUT,
        )
    return await analyze_images_with_omniroute(
        frames,
        prompt=prompt,
        max_tokens=PHOTO_ANALYSIS_MAX_TOKENS,
        timeout=PHOTO_ANALYSIS_TIMEOUT,
    )
