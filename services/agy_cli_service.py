"""Direct Antigravity CLI (`agy`) backend for text, vision, and tool-calling orchestration."""

import asyncio
import base64
import io
import json
import logging
import os
import tempfile
import time
import uuid
from typing import Any, Optional

from config import (
    AGY_CLI_BIN,
    AGY_EFFORT,
    OMNIROUTE_AGENT_MODEL,
    OMNIROUTE_TIMEOUT,
    VISION_MAX_IMAGE_SIDE,
)

logger = logging.getLogger(__name__)

_VALID_EFFORTS = {"low", "medium", "high", "xhigh", "max"}

_TOOL_CALL_SCHEMA = json.dumps({
    "type": "object",
    "properties": {
        "content": {"type": ["string", "null"]},
        "tool_calls": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "arguments": {"type": "object"},
                },
                "required": ["name", "arguments"],
            },
        },
    },
    "required": ["content", "tool_calls"],
}, ensure_ascii=False)


def is_agy_cli_available() -> bool:
    """Return True when the `agy` CLI binary exists and is executable."""
    return bool(AGY_CLI_BIN and os.path.isfile(AGY_CLI_BIN) and os.access(AGY_CLI_BIN, os.X_OK))


def _normalize_agy_model(model: str) -> str:
    m = (model or OMNIROUTE_AGENT_MODEL or "gemini-4-hydrogen-low").strip()
    for prefix in ("agy/", "antigravity/"):
        if m.startswith(prefix):
            m = m[len(prefix):]
            break
    return m or "gemini-4-hydrogen-low"


def _resolve_agy_effort(agy_model: str, effort: str = "") -> str:
    """Resolve explicit `--effort` value so bot calls never inherit a high global CLI default."""
    explicit = (effort or "").strip().lower()
    if explicit in _VALID_EFFORTS:
        return explicit
    lowered = (agy_model or "").strip().lower()
    for suffix in ("xhigh", "high", "medium", "low"):
        if lowered.endswith(f"-{suffix}"):
            return suffix
    default_effort = (AGY_EFFORT or "low").strip().lower()
    return default_effort if default_effort in _VALID_EFFORTS else "low"


def _mime_to_ext(mime: str) -> str:
    m = (mime or "").lower()
    if "png" in m:
        return ".png"
    if "webp" in m:
        return ".webp"
    if "gif" in m:
        return ".gif"
    return ".jpg"


def _shrink_image_for_vision(raw_bytes: bytes, ext: str, max_side: int = VISION_MAX_IMAGE_SIDE) -> tuple[bytes, str]:
    """Downscale oversized images before passing to `agy` vision to cut image token burn."""
    if not raw_bytes or max_side <= 0:
        return raw_bytes, ext
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            w, h = img.size
            if max(w, h) <= max_side:
                return raw_bytes, ext
            scale = max_side / float(max(w, h))
            new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
            resized = img.resize(new_size, Image.Resampling.LANCZOS)
            if resized.mode not in ("RGB", "L"):
                resized = resized.convert("RGB")
            buf = io.BytesIO()
            resized.save(buf, format="JPEG", quality=82, optimize=True)
            return buf.getvalue(), ".jpg"
    except Exception:
        return raw_bytes, ext


def _format_messages_block(
    messages: list[dict[str, Any]],
    tmpdir: str,
) -> tuple[list[str], int]:
    """Format OpenAI-style messages into prompt sections and dump any inline base64 images to tmpdir."""
    sections: list[str] = []
    img_seq = 0

    for msg in messages:
        role = str(msg.get("role") or "user").upper()
        content = msg.get("content")
        parts_text: list[str] = []

        if isinstance(content, str) and content:
            parts_text.append(content)
        elif isinstance(content, list):
            for item in content:
                if not isinstance(item, dict):
                    continue
                itype = item.get("type")
                if itype == "text" and item.get("text"):
                    parts_text.append(str(item["text"]))
                elif itype == "image_url":
                    url = str((item.get("image_url") or {}).get("url") or "")
                    if url.startswith("data:") and ";base64," in url:
                        header, b64_data = url.split(";base64,", 1)
                        mime = header[5:]
                        img_seq += 1
                        ext = _mime_to_ext(mime)
                        raw_bytes = base64.b64decode(b64_data)
                        raw_bytes, ext = _shrink_image_for_vision(raw_bytes, ext)
                        img_path = os.path.join(tmpdir, f"image_{img_seq:02d}{ext}")
                        with open(img_path, "wb") as fh:
                            fh.write(raw_bytes)
                        parts_text.append(f"[Прикреплённое изображение #{img_seq}: {img_path}]")

        if role == "ASSISTANT" and msg.get("tool_calls"):
            tc_summary = json.dumps(msg["tool_calls"], ensure_ascii=False)
            parts_text.append(f"[TOOL_CALLS]: {tc_summary}")
        if role == "TOOL":
            call_id = msg.get("tool_call_id") or ""
            sections.append(f"[TOOL_RESULT id={call_id}]\n" + "\n".join(parts_text))
            continue

        if parts_text:
            sections.append(f"[{role}]\n" + "\n".join(parts_text))

    return sections, img_seq


def _vision_instruction(img_count: int) -> str:
    if img_count > 1:
        return (
            "[VISION INSTRUCTION]\n"
            "Прочитай ВСЕ прикреплённые изображения параллельно за один ход через read_file "
            "и сразу ответь на запрос пользователя. Не выдумывай содержимое."
        )
    return (
        "[VISION INSTRUCTION]\n"
        "Прочитай прикреплённый файл изображения через read_file и ответь на запрос пользователя. "
        "Не выдумывай содержимое, если не прочитал файл."
    )


def _extract_prompt_and_images(
    messages: list[dict[str, Any]],
    system_prompt: str,
    tmpdir: str,
) -> tuple[str, bool]:
    """Convert OpenAI-style messages (including data:image base64 parts) into a prompt + temp image files."""
    sections: list[str] = []
    if system_prompt:
        sections.append(f"[SYSTEM INSTRUCTIONS]\n{system_prompt}\n[/SYSTEM INSTRUCTIONS]")

    msg_sections, img_seq = _format_messages_block(messages, tmpdir)
    sections.extend(msg_sections)

    has_images = img_seq > 0
    if has_images:
        sections.append(_vision_instruction(img_seq))

    return "\n\n".join(sections), has_images


def _extract_delta_prompt(
    messages: list[dict[str, Any]],
    tmpdir: str,
    has_tools: bool = False,
) -> tuple[str, bool]:
    """Extract only the new messages after the last assistant turn for `--conversation` resume."""
    last_asst = -1
    for idx in range(len(messages) - 1, -1, -1):
        if str(messages[idx].get("role") or "").lower() == "assistant":
            last_asst = idx
            break
    delta_msgs = messages[last_asst + 1:] if last_asst >= 0 else messages
    if not delta_msgs:
        return "", False

    sections, img_seq = _format_messages_block(delta_msgs, tmpdir)
    if img_seq > 0:
        sections.append(_vision_instruction(img_seq))
    if has_tools:
        sections.append(
            '[JSON MODE] НЕ вызывай встроенные CLI-тулзы. Верни JSON: '
            '{"content": null, "tool_calls": [{"name": "...", "arguments": {...}}]} '
            'или финальный {"content": "<ответ>", "tool_calls": []}.'
        )
    return "\n\n".join(sections), img_seq > 0


def _format_tools_instruction(tools: list[dict[str, Any]]) -> str:
    lines: list[str] = [
        "[EXTERNAL TOOLS — JSON MODE]",
        "НЕ вызывай встроенные CLI-инструменты (read_file, run_command и т.п.).",
        'Вызов инструмента: {"content": null, "tool_calls": [{"name": "<tool>", "arguments": {...}}]}.',
        'Финальный ответ: {"content": "<ответ>", "tool_calls": []}.',
        "Инструменты:",
    ]
    for t in tools:
        fn = t.get("function") if isinstance(t, dict) else None
        if not isinstance(fn, dict):
            continue
        name = fn.get("name", "")
        desc = (fn.get("description") or "").strip().replace("\n", " ")[:110]
        params = fn.get("parameters") or {}
        props = params.get("properties") or {}
        req = set(params.get("required") or [])
        arg_parts = []
        for pname, pinfo in list(props.items())[:8]:
            ptype = pinfo.get("type", "any") if isinstance(pinfo, dict) else "any"
            mark = "*" if pname in req else ""
            arg_parts.append(f"{pname}{mark}:{ptype}")
        sig = ",".join(arg_parts)
        lines.append(f"- {name}({sig}): {desc}")
    return "\n".join(lines)


def _parse_json_dict(text: str) -> Optional[dict[str, Any]]:
    raw = (text or "").strip()
    if not raw:
        return None
    cleaned = raw
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            cleaned = "\n".join(lines[1:-1]).strip()
    candidates = [cleaned]
    start = cleaned.rfind("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidates.append(cleaned[start:end + 1])
    for cand in candidates:
        try:
            parsed = json.loads(cand)
            if isinstance(parsed, dict) and ("content" in parsed or "tool_calls" in parsed):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


def _extract_structured_tool_payload(data: dict[str, Any]) -> Optional[dict[str, Any]]:
    so = data.get("structured_output")
    if isinstance(so, dict) and ("content" in so or "tool_calls" in so):
        inner = so.get("content")
        if isinstance(inner, str) and not (so.get("tool_calls") or []):
            nested = _parse_json_dict(inner)
            if nested is not None:
                return nested
        return so
    return _parse_json_dict(str(data.get("response") or ""))


def _parse_agy_json_output(stdout_text: str) -> dict[str, Any]:
    raw = (stdout_text or "").strip()
    if not raw:
        raise RuntimeError("Antigravity CLI вернул пустой ответ")
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    return json.loads(raw)


async def _run_agy_once(
    prompt_text: str,
    agy_model: str,
    effective_effort: str,
    tmpdir: str,
    *,
    has_images: bool,
    has_tools: bool,
    conversation_id: str,
    effective_timeout: int,
) -> tuple[dict[str, Any], float]:
    cmd = [
        AGY_CLI_BIN,
        "-p", prompt_text,
        "--model", agy_model,
        "--effort", effective_effort,
        "--output-format", "json",
        "--disable-slash-commands",
        "--add-dir", tmpdir,
    ]
    if conversation_id:
        cmd.extend(["--conversation", conversation_id])
    if has_images:
        cmd.append("--dangerously-skip-permissions")
    if has_tools:
        cmd.extend(["--json-schema", _TOOL_CALL_SCHEMA])

    started = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=tmpdir,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=effective_timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
            await proc.wait()
        except Exception:
            pass
        raise RuntimeError(f"Antigravity {agy_model}: таймаут после {effective_timeout} секунд")

    elapsed = time.monotonic() - started
    stdout_text = stdout_b.decode("utf-8", errors="replace")
    stderr_text = stderr_b.decode("utf-8", errors="replace").strip()

    if proc.returncode != 0:
        err_detail = (stderr_text or stdout_text)[:400]
        raise RuntimeError(f"Antigravity {agy_model}: код {proc.returncode}: {err_detail}")

    data = _parse_agy_json_output(stdout_text)
    if data.get("status") and data.get("status") != "SUCCESS":
        raise RuntimeError(f"Antigravity {agy_model}: status={data.get('status')}")
    return data, elapsed


async def agy_chat(
    messages: list[dict[str, Any]],
    system_prompt: str = "",
    model: str = "",
    tools: Optional[list[dict[str, Any]]] = None,
    timeout: Optional[int] = None,
    progress_cb: Optional[Any] = None,
    conversation_id: str = "",
    effort: str = "",
) -> dict[str, Any]:
    """Execute a chat/vision/tool request directly via the local `agy` CLI."""
    if not is_agy_cli_available():
        raise RuntimeError(f"Antigravity CLI не найден или не исполняем: {AGY_CLI_BIN}")

    agy_model = _normalize_agy_model(model)
    effective_effort = _resolve_agy_effort(agy_model, effort)
    effective_timeout = int(timeout if timeout is not None else OMNIROUTE_TIMEOUT)

    with tempfile.TemporaryDirectory(prefix="agy_bot_") as tmpdir:
        if progress_cb is not None:
            try:
                res = progress_cb({"status": f"Antigravity ({agy_model})"})
                if asyncio.iscoroutine(res):
                    await res
            except Exception:
                pass

        resumed_conv_id = ""
        data: Optional[dict[str, Any]] = None
        elapsed = 0.0

        # Fast path: resume an existing agent conversation with only the new tool-result delta
        # so Antigravity hits server-side prompt cache instead of re-sending ~15k tokens cold.
        if conversation_id:
            delta_prompt, delta_has_images = _extract_delta_prompt(messages, tmpdir, has_tools=bool(tools))
            if delta_prompt:
                try:
                    data, elapsed = await _run_agy_once(
                        delta_prompt,
                        agy_model,
                        effective_effort,
                        tmpdir,
                        has_images=delta_has_images,
                        has_tools=bool(tools),
                        conversation_id=conversation_id,
                        effective_timeout=effective_timeout,
                    )
                    resumed_conv_id = conversation_id
                except Exception as resume_err:
                    logger.warning(
                        "agy_chat: resume conversation %s failed (%s), retrying fresh",
                        conversation_id[:12],
                        resume_err,
                    )

        if data is None:
            prompt_text, has_images = _extract_prompt_and_images(messages, system_prompt, tmpdir)
            if tools:
                prompt_text = f"{prompt_text}\n\n{_format_tools_instruction(tools)}"
            data, elapsed = await _run_agy_once(
                prompt_text,
                agy_model,
                effective_effort,
                tmpdir,
                has_images=has_images,
                has_tools=bool(tools),
                conversation_id="",
                effective_timeout=effective_timeout,
            )

        out_conv_id = str(data.get("conversation_id") or resumed_conv_id or "")
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        logger.info(
            "agy_chat: model=%s effort=%s resumed=%s turns=%s in=%s cached=%s out=%s think=%s [%.1fs]",
            agy_model,
            effective_effort,
            bool(resumed_conv_id),
            data.get("num_turns", "?"),
            usage.get("input_tokens", "?"),
            usage.get("cache_read_tokens", "?"),
            usage.get("output_tokens", "?"),
            usage.get("thinking_tokens", "?"),
            elapsed,
        )

        meta: dict[str, Any] = {}
        if out_conv_id:
            meta["_agy_conversation_id"] = out_conv_id
        if usage:
            meta["_agy_usage"] = usage

        so = _extract_structured_tool_payload(data) if tools else None
        if tools and isinstance(so, dict):
            raw_calls = so.get("tool_calls") or []
            oa_calls = []
            for tc in raw_calls:
                if not isinstance(tc, dict) or not tc.get("name"):
                    continue
                args_obj = tc.get("arguments")
                args_str = json.dumps(args_obj if isinstance(args_obj, dict) else {}, ensure_ascii=False)
                oa_calls.append({
                    "id": f"call_{uuid.uuid4().hex[:8]}",
                    "type": "function",
                    "function": {"name": str(tc["name"]), "arguments": args_str},
                })
            content = so.get("content")
            msg_out: dict[str, Any] = {
                "role": "assistant",
                "content": str(content) if content else None,
            }
            if oa_calls:
                msg_out["tool_calls"] = oa_calls
                return {"choices": [{"finish_reason": "tool_calls", "message": msg_out}], **meta}
            return {"choices": [{"finish_reason": "stop", "message": msg_out}], **meta}

        response_text = str(data.get("response") or "").strip()
        unwrapped = _parse_json_dict(response_text)
        if unwrapped is not None and isinstance(unwrapped.get("content"), str):
            response_text = unwrapped["content"].strip()
        return {
            "choices": [{
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": response_text},
            }],
            **meta,
        }
