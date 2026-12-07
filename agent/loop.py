"""
Agent orchestration loop — _sonnet_call, _execute_tool, run_agent, classify_agent_intent.

Supporting modules: workspace, safety, search, media, sandbox, tools, tg_api, prompts.
"""
import asyncio
import ipaddress
import json
import logging
import html
import os
import re
import socket
from typing import Any, Callable, Optional, Tuple
from urllib.parse import urlparse

from services.code_service import generate_project_with_gemini
from services.security_utils import is_safe_url

from services.omniroute_service import (
    analyze_image_with_omniroute,
    gemini_contents_to_openai_messages,
    gemini_tools_to_openai,
    omniroute_chat,
    omniroute_text,
    openai_response_to_gemini,
)
logger = logging.getLogger(__name__)

from config import (
    AGENT_CLASSIFY_MAX_TOKENS,
    AGENT_CLASSIFY_TIMEOUT,
    AGENT_MAX_STEPS,
    AGENT_OLD_TOOL_RESULT_MAX_CHARS,
    AGENT_PROJECT_TIMEOUT,
    AGENT_SONNET_MAX_TOKENS,
    AGENT_SONNET_TIMEOUT,
    AGENT_TOOL_RESULT_MAX_CHARS,
    AGY_REUSE_CONVERSATION,
    GROQ_CLASSIFIER_MODEL,
    NEWS_EMOJI_IDS,
    OMNIROUTE_AGENT_MODEL,
    get_cookie_path,
)

_E = NEWS_EMOJI_IDS


from .workspace import AgentWorkspace
from .safety import _DebounceHook, _ToolBudget

# ── Firecrawl helpers ────────────────────────────────────────────
from .search import _fc_search, _fc_scrape
from .tools import _tool_fetch_json, _ast_eval, _tool_read_bot_logs, _tool_send_workspace_file, _tool_create_file
from .tg_api import _PRIVILEGED, handle_tg_tool
from .sandbox import _tool_run_python, _tool_run_shell, _tool_analyze_image, _tool_analyze_audio, _tool_playwright_browse

# ── Media tools ─────────────────────────────────────────────────
from .media import (
    _tool_search_image, _tool_generate_image, _tool_list_image_models,
    _tool_download_image, _tool_download_video, _tool_search_video,
    _tool_tts, _tool_qr_code, _tool_translate,
)

from .prompts import _TOOLS, _build_system
from .social import (
    resolve_safe_host as _resolve_safe_host,
    run_exec as _run_exec,
    tool_fetch_tiktok_profile as _tool_fetch_tiktok_profile,
    tool_fetch_with_cookies as _tool_fetch_with_cookies,
)
from .status import (
    AgentStatusTracker,
    extract_user_task_preview as _extract_user_task_preview,
)


_LEAKED_REASONING_RE = re.compile(
    r"(?:^|\n)\s*(?:"
    r"<think>|"
    r"мне нужно разобраться|"
    r"мне нужно проверить|"
    r"давай подумаем|"
    r"сначала я (?:проверю|поищу|вызову|посмотрю|сделаю)|"
    r"i need to (?:check|figure out|search|call|verify)|"
    r"let me (?:think|check|analyze)"
    r")",
    re.IGNORECASE,
)


def _looks_like_leaked_reasoning(text: str) -> bool:
    """Detect leaked chain-of-thought prefixes that must be cleaned via the reply tool."""
    return bool(_LEAKED_REASONING_RE.search((text or "")[:400]))


def _compact_tool_messages(messages: list[dict]) -> list[dict]:
    """Keep the newest tool-response batch full and trim older verbose tool outputs to save quota."""
    # Find index of the last contiguous block of role='tool' messages
    last_tool_end = -1
    for idx in range(len(messages) - 1, -1, -1):
        if messages[idx].get("role") == "tool":
            last_tool_end = idx
            break
    last_tool_start = last_tool_end
    while last_tool_start > 0 and messages[last_tool_start - 1].get("role") == "tool":
        last_tool_start -= 1

    compacted: list[dict] = []
    for idx, msg in enumerate(messages):
        if msg.get("role") != "tool":
            compacted.append(msg)
            continue
        content = str(msg.get("content") or "")
        is_recent = last_tool_start <= idx <= last_tool_end
        limit = AGENT_TOOL_RESULT_MAX_CHARS if is_recent else AGENT_OLD_TOOL_RESULT_MAX_CHARS
        if len(content) > limit:
            content = content[:limit] + f"\n[...сокращено для экономии контекста, было {len(content)} симв.]"
        compacted.append({**msg, "content": content})
    return compacted


_TG_ACTION_RE = re.compile(
    r"(?:забан|разбан|кикн|выкин|мут|замут|огранич|повыс|админ|модер|"
    r"закреп|откреп|удал[иь]|перешл|скопир|опрос|голосован|poll|"
    r"реакц|стикер|аватар|описан|назван|инвайт|приглас|ссылк\w*\s+приглаш|"
    r"топик|форум|локац|координат|контакт|кубик|кости|dice|кружоч|лог[иа]|"
    r"участник|чата|чат\b|tg_|telegram|\bban\b|\bkick\b|\bmute\b|\bpin\b|\bpoll\b|\bavatar\b|\blog\b)",
    re.IGNORECASE,
)


def _select_tools_for_user(is_owner: bool, reply_only: bool = False, task: str = "") -> list[dict]:
    if reply_only:
        return [t for t in _TOOLS if t.get("name") == "reply"]
    base = _TOOLS if is_owner else [t for t in _TOOLS if t.get("name") not in _PRIVILEGED]
    if task and not _TG_ACTION_RE.search(task):
        return [
            t for t in base
            if not str(t.get("name") or "").startswith("tg_") and t.get("name") != "read_bot_logs"
        ]
    return base


async def _sonnet_call(
    contents: list,
    is_owner: bool = False,
    *,
    reply_only: bool = False,
    progress_cb: Optional[Callable[[dict], Any]] = None,
    conversation_id: str = "",
    task: str = "",
) -> dict:
    import time as _t
    errors = []
    if len(contents) > 31:
        contents = [contents[0]] + contents[-30:]

    system = _build_system(is_owner)
    active_tools = _select_tools_for_user(is_owner=is_owner, reply_only=reply_only, task=task)
    tools = gemini_tools_to_openai(active_tools)
    messages = _compact_tool_messages(gemini_contents_to_openai_messages(contents))

    current_max_tokens = AGENT_SONNET_MAX_TOKENS
    call_messages = list(messages)
    active_conv_id = conversation_id

    for attempt in range(2):
        started = _t.monotonic()
        if progress_cb and attempt > 0:
            try:
                res = progress_cb({"retry_attempt": attempt + 1, "max_tokens": current_max_tokens})
                if asyncio.iscoroutine(res):
                    await res
            except Exception:
                pass
        try:
            call_kwargs: dict[str, Any] = {
                "messages": call_messages,
                "system_prompt": system,
                "model": OMNIROUTE_AGENT_MODEL,
                "max_tokens": current_max_tokens,
                "tools": tools,
                "timeout": AGENT_SONNET_TIMEOUT,
                "retries": 2,
            }
            if progress_cb is not None:
                call_kwargs["progress_cb"] = progress_cb
            if active_conv_id:
                call_kwargs["conversation_id"] = active_conv_id
            data = await omniroute_chat(**call_kwargs)
            if not data:
                raise RuntimeError(f'OmniRoute ({OMNIROUTE_AGENT_MODEL}) не ответил')
        except Exception as error:
            errors.append(f"{type(error).__name__}: {error}")
            logger.warning(
                "agent: OmniRoute %s attempt %d failed [%.1fs]: %s: %s",
                OMNIROUTE_AGENT_MODEL,
                attempt + 1,
                _t.monotonic() - started,
                type(error).__name__,
                error,
            )
            had_conv = bool(active_conv_id)
            active_conv_id = ""
            # omniroute_chat already handles transport retries internally; only retry outer loop
            # when resetting a stale conversation_id (agy direct mode).
            if had_conv and attempt < 1:
                await asyncio.sleep(2)
                continue
            break

        choice = (data.get("choices") or [{}])[0]
        finish_reason = choice.get("finish_reason", "?")
        logger.info(
            "agent: OmniRoute %s raw finish=%s has_tools=%s",
            OMNIROUTE_AGENT_MODEL,
            finish_reason,
            bool((choice.get("message") or {}).get("tool_calls")),
        )
        result = openai_response_to_gemini(data)
        if data.get("_agy_conversation_id"):
            result["_agy_conversation_id"] = data["_agy_conversation_id"]
        elapsed = _t.monotonic() - started
        function_calls = [part.get("functionCall") for part in result.get("content", {}).get("parts", []) if "functionCall" in part]
        text = " ".join(part.get("text", "") for part in result.get("content", {}).get("parts", []) if "text" in part).strip()
        if function_calls:
            logger.info("agent: OmniRoute %s tool calls [%.1fs]: %s", OMNIROUTE_AGENT_MODEL, elapsed, [call['name'] for call in function_calls])
            return result
        if text:
            logger.info("agent: OmniRoute %s text [%.1fs] (%d chars)", OMNIROUTE_AGENT_MODEL, elapsed, len(text))
            return result
        errors.append(f"OmniRoute {OMNIROUTE_AGENT_MODEL}: пустой ответ (finish={finish_reason})")
        active_conv_id = ""
        if finish_reason == "length" and attempt < 1:
            current_max_tokens = min(max(current_max_tokens * 2, 32_768), 65_536)
            call_messages = list(messages) + [{
                "role": "user",
                "content": "[СИСТЕМА: предыдущий ответ упёрся в лимит токенов (finish=length). Сделай код/ответ компактнее без лишних комментариев и сразу вызови нужный инструмент.]",
            }]

    first = errors[0][:300] if errors else "неизвестная ошибка"
    rest = f" + ещё {len(errors) - 1}" if len(errors) > 1 else ""
    return {"_error": f"OmniRoute ({OMNIROUTE_AGENT_MODEL}): {first}{rest}"}

# ── Execute one tool ─────────────────────────────────────────────


async def _execute_tool(
    name: str, args: dict,
    debounce: _DebounceHook, budget: _ToolBudget,
    status_cb: Callable, send_cb: Optional[Callable],
    ws: AgentWorkspace,
    is_owner: bool = False,
    chat_id: int = 0,
) -> Tuple[str, Optional[dict]]:
    # Tool aliases (Groq model may use different names)
    if name == "web_scrape":
        name = "scrape_url"

    async def _st(t):
        try: await status_cb(t)
        except Exception as e: logger.debug(f"status_cb suppressed: {e}")

    async def _send(m):
        if send_cb:
            try: await send_cb(m)
            except Exception as e: logger.warning(f"send_cb: {e}")

    if name in _PRIVILEGED and not is_owner:
        return "Недостаточно прав. Это действие доступно только администраторам.", None

    if e := debounce.check(name, args): return e, None
    if e := budget.charge(name):        return e, None

    if name == "think":
        thought = str(args.get("thought", ""))
        logger.info("[think] private plan recorded (%d chars)", len(thought))
        await _st("Планирую следующий шаг...")
        return "ok", None

    if name == "web_search":
        q = (args.get("query") or "").strip()
        if not q:
            return "Ошибка: пустой поисковый запрос. Уточни что искать.", None
        await _st(f"Ищу: «{html.escape(q[:80])}»")
        return await _fc_search(q), None
    if name == "scrape_url":
        url = (args.get("url") or "").strip()
        if not url:
            return "Ошибка: пустой URL. Укажи ссылку для парсинга.", None
        await _st("Читаю страницу...")
        return await _fc_scrape(url), None

    if name == "generate_project":
        await _st("Генерирую проект...")
        try:
            p = await asyncio.wait_for(generate_project_with_gemini(args.get("prompt", "")), timeout=AGENT_PROJECT_TIMEOUT)
        except asyncio.TimeoutError:
            return "generate_project timed out.", None
        if p.get("ok"):
            return "__PROJECT_DONE__", p
        return f"Project gen failed: {p.get('error', '?')}", None

    if name == "reply":
        return args.get("text", "Done."), None

    if name == "send_with_buttons":
        text = args.get("text", "")
        rows = args.get("buttons", [])
        await _send({"type": "inline_buttons", "text": text, "buttons": rows})
        return "[ОТПРАВЛЕНО] Сообщение с кнопками отправлено.", None

    # ── Telegram API tools ───────────────────────────────────────────
    if name.startswith("tg_"):
        result = await handle_tg_tool(name, args, ws, _send, chat_id, _st)
        if not result[0].startswith("Unknown tg tool:"):
            return result
    if name == "fetch_tiktok_profile":
        return await _tool_fetch_tiktok_profile(args.get("username", "")), None

    if name == "fetch_with_cookies":
        return await _tool_fetch_with_cookies(args.get("url", ""), args.get("output_format", "")), None

    if name == "search_and_send_image":
        return await _tool_search_image(
            args.get("query", ""), args.get("description", ""), _send, status_cb
        ), None

    if name == "search_and_send_video":
        return await _tool_search_video(
            args.get("query", ""), args.get("description", ""),
            args.get("creator", ""), _send, status_cb
        ), None

    if name == "list_image_models":
        await _st("Запрашиваю модели OpenAI...")
        return await _tool_list_image_models(), None

    if name == "generate_image":
        await _st("Генерирую картинку...")
        return await _tool_generate_image(
            args.get("prompt", ""), _send,
            provider=args.get("provider", "gemini"),
            model=args.get("model", ""),
        ), None

    if name == "download_image":
        await _st("Скачиваю картинку...")
        return await _tool_download_image(args.get("url", ""), args.get("caption", ""), _send), None

    if name == "download_video":
        await _st("Скачиваю видео (до 2 мин)...")
        return await _tool_download_video(args.get("url", ""), args.get("caption", ""), _send), None

    if name == "text_to_speech":
        await _st("Озвучиваю...")
        return await _tool_tts(args.get("text", ""), args.get("voice", "Kore"), args.get("language", "ru-RU"), _send), None

    if name == "run_python":
        code = args.get("code", "")
        safe_code = html.escape(code[:300])
        await _st(f"Запускаю Python в sandbox:\n<pre><code class=\"language-python\">{safe_code}{'…' if len(code) > 300 else ''}</code></pre>")
        return await _tool_run_python(code, ws, _st), None

    if name == "analyze_audio":
        await _st("Анализирую аудио...")
        return await _tool_analyze_audio(
            path=args.get("path", ""), question=args.get("question", ""), ws=ws
        ), None

    if name == "analyze_image":
        await _st("Анализирую изображение...")
        return await _tool_analyze_image(
            path=args.get("path", ""), question=args.get("question", ""), ws=ws
        ), None

    if name == "run_shell":
        cmd = args.get("command", "")
        safe_cmd = html.escape(cmd[:300])
        await _st(f"Выполняю команду в sandbox:\n<pre><code class=\"language-bash\">{safe_cmd}</code></pre>")
        return await _tool_run_shell(cmd, ws, _st), None

    if name == "playwright_browse":
        await _st(f"Открываю браузер: {args.get('url', '')[:80]}...")
        return await _tool_playwright_browse(
            url=args.get("url", ""),
            action=args.get("action", "screenshot"),
            selector=args.get("selector", ""),
            value=args.get("value", ""),
            js_code=args.get("js_code", ""),
            ws=ws, status_cb=_st, send_cb=send_cb,
        ), None

    if name == "write_file":
        path, content = args.get("path", "file.txt"), args.get("content", "")
        ws.write(path, content)
        return f"Written: {path} ({len(content)} chars)", None

    if name == "read_bot_logs":
        if not is_owner:
            return "Недостаточно прав. Это действие доступно только администраторам.", None
        log_text = await _tool_read_bot_logs(args.get("lines", 100))
        display = log_text[-2500:] if len(log_text) > 2500 else log_text
        safe_log = html.escape(display)
        await _st(f"<b>Логи бота:</b>\n<pre><code>{safe_log}</code></pre>")
        return log_text, None

    if name == "read_file":
        return ws.read(args.get("path", "")), None

    if name == "fetch_json":
        await _st(f"{args.get('url', '')[:60]}...")
        return await _tool_fetch_json(args.get("url", "")), None

    if name == "calculate":
        return _ast_eval(args.get("expression", "0")), None

    if name == "qr_code":
        await _st("Генерирую QR...")
        return await _tool_qr_code(args.get("text", ""), args.get("caption", ""), _send), None

    if name == "translate":
        await _st(f"Перевожу на {args.get('target_language', '?')}...")
        return await _tool_translate(args.get("text", ""), args.get("target_language", "English")), None

    if name == "send_workspace_file":
        await _st(f"Отправляю файл из workspace: {args.get('path', '')}...")
        return await _tool_send_workspace_file(
            args.get("path", ""),
            args.get("caption", ""),
            ws,
            _send,
            media_type=args.get("media_type", "auto"),
        ), None

    if name == "create_file":
        await _st(f"Создаю {args.get('filename', '')}...")
        return await _tool_create_file(
            args.get("filename", "file.txt"), args.get("content", ""),
            args.get("caption", ""), _send,
        ), None

    if name == "vision":
        path = args.get("path", "")
        prompt = args.get("prompt", "Опиши это изображение.")
        if not path:
            return "Укажи путь к файлу в workspace.", None
        try:
            safe_path = ws._safe_path(path)
        except ValueError as e:
            return f"Доступ запрещён: {e}", None
        if not os.path.isfile(safe_path):
            return f"Файл не найден: {path}. Используй путь внутри workspace.", None
        await _st("Анализирую изображение...")
        try:
            with open(safe_path, "rb") as f:
                img_bytes = f.read()
        except Exception as e:
            return f"Не могу прочитать файл: {e}", None
        try:
            result = await analyze_image_with_omniroute(img_bytes, prompt)
        except Exception as e:
            return f"Vision ошибка: {type(e).__name__}: {e}", None
        if result:
            return result, None
        return "Vision анализ не дал результата.", None
    return f"Unknown tool: {name}", None


# ── Public API ───────────────────────────────────────────────────

async def run_agent(
    task: str,
    chat_id: int,
    username: str,
    status_cb: Callable[[str], Any],
    send_media_cb: Optional[Callable] = None,
    is_owner: bool = False,
    initial_files: Optional[dict] = None,
) -> Tuple[Optional[str], Optional[dict]]:

    import time as _time
    from state import chat_workspaces as _cws
    _existing = _cws.get(chat_id)
    _existing_path = _existing["path"] if _existing else ""
    ws = AgentWorkspace(existing_path=_existing_path)
    _cws[chat_id] = {"path": ws.host_path, "ts": _time.time()}
    if initial_files:
        ws.preload(initial_files)
    debounce = _DebounceHook()
    budget   = _ToolBudget()
    contents: list = [{"role": "user", "parts": [{"text": f"Задача от {username}:\n{task}"}]}]

    async def _st(t):
        try: await status_cb(t)
        except Exception as e: logger.debug(f"status_cb suppressed: {e}")

    tracker = AgentStatusTracker(task)

    async def _tool_status_cb(sub_text: str) -> None:
        tracker.current_substatus = str(sub_text or "").strip()
        await _st(tracker.fmt_status(tracker.last_tool, tracker.last_args))

    agy_conv_id = ""

    async def _call_sonnet_tracked(contents_arg: list, *, is_owner_arg: bool, reply_only_arg: bool = False) -> dict:
        import inspect
        extra: dict[str, Any] = {}
        try:
            sig_target = getattr(_sonnet_call, "side_effect", None)
            if not callable(sig_target):
                sig_target = _sonnet_call
            params = inspect.signature(sig_target).parameters
            if "progress_cb" in params:
                extra["progress_cb"] = tracker.on_llm_progress
            if "conversation_id" in params and AGY_REUSE_CONVERSATION and agy_conv_id:
                extra["conversation_id"] = agy_conv_id
            if "task" in params and tracker.task_preview:
                extra["task"] = tracker.task_preview
        except Exception:
            pass
        return await _sonnet_call(contents_arg, is_owner=is_owner_arg, reply_only=reply_only_arg, **extra)

    async def _run_with_live_timer(coro, interval: float = 2.0):
        stop_evt = asyncio.Event()

        async def _ticker():
            while not stop_evt.is_set():
                try:
                    await asyncio.wait_for(stop_evt.wait(), timeout=interval)
                    break
                except asyncio.TimeoutError:
                    await _st(tracker.fmt_status(tracker.last_tool, tracker.last_args))

        ticker_task = asyncio.create_task(_ticker())
        try:
            return await coro
        finally:
            stop_evt.set()
            ticker_task.cancel()
            try:
                await ticker_task
            except (asyncio.CancelledError, Exception):
                pass

    last_text_reply = ""
    text_only_strikes = 0
    reply_only_next = False

    for step in range(AGENT_MAX_STEPS):
        tracker.reset_step_timer()
        await _st(tracker.fmt_status(tracker.last_tool, tracker.last_args))

        if AGENT_MAX_STEPS - step <= 3:
            contents.append({"role": "user", "parts": [{"text":
                f"\n[СИСТЕМА: осталось {AGENT_MAX_STEPS - step} шагов. Завершай.]"
            }]})

        candidate = await _run_with_live_timer(
            _call_sonnet_tracked(contents, is_owner_arg=is_owner, reply_only_arg=reply_only_next)
        )

        if candidate.get("_agy_conversation_id"):
            agy_conv_id = str(candidate["_agy_conversation_id"])

        if candidate.get("_error"):
            if last_text_reply:
                logger.warning(
                    "agent: follow-up turn failed (%s); returning previously generated text reply (%d chars)",
                    candidate["_error"],
                    len(last_text_reply),
                )
                return last_text_reply, None
            return f"Модели недоступны: {candidate['_error']}", None

        parts = candidate.get("content", {}).get("parts", [])
        if not parts:
            if last_text_reply:
                return last_text_reply, None
            return f"Агент не смог ответить. Причина: {candidate.get('_finish', 'пустой ответ')}", None

        contents.append({"role": "model", "parts": parts})
        fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]

        if not fn_calls:
            raw_text = "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()
            if raw_text and not _looks_like_leaked_reasoning(raw_text):
                return raw_text, None
            if raw_text:
                last_text_reply = raw_text
            text_only_strikes += 1
            if text_only_strikes >= 2 and last_text_reply:
                return last_text_reply, None
            reply_only_next = True
            tracker.last_tool, tracker.last_args = "reply", {}
            contents.append({"role": "user", "parts": [{"text":
                "[СИСТЕМА: не отвечай обычным текстом. Заверши задачу строго через инструмент reply.]"
            }]})
            continue

        text_only_strikes = 0
        reply_only_next = False

        tool_responses: list = []
        for fn in fn_calls:
            name = fn.get("name", "")
            args = fn.get("args", {})
            tracker.last_tool, tracker.last_args = name, args
            tracker.current_substatus = ""
            await _st(tracker.fmt_status(name, args))
            result, project = await _run_with_live_timer(
                _execute_tool(
                    name, args, debounce, budget, _tool_status_cb, send_media_cb, ws,
                    is_owner=is_owner, chat_id=chat_id,
                )
            )
            tracker.current_substatus = ""
            tracker.record_completed(name, args)
            if name == "generate_project" and project is not None:
                return None, project
            if name == "reply":
                return result, None
            tool_responses.append({
                "functionResponse": {"name": name, "response": {"result": result}}
            })
        tracker.last_tool, tracker.last_args = "think", {}
        contents.append({"role": "user", "parts": tool_responses})

    return "Agent exhausted all steps.", None


from .classifiers import (
    _INTENT_CLASSIFY_SYSTEM,
    classify_agent_intent as _classify_agent_intent_impl,
    classify_agent_intent_fast as _classify_agent_intent_fast_impl,
    classify_media_mode as _classify_media_mode_impl,
    fast_classify_text as _fast_classify_text_impl,
)


async def _fast_classify_text(prompt: str, system: str, *, allow_omniroute_fallback: bool = True) -> Optional[str]:
    return await _fast_classify_text_impl(
        prompt, system, allow_omniroute_fallback=allow_omniroute_fallback, omniroute_text_fn=omniroute_text,
    )


async def classify_agent_intent_fast(prompt: str) -> Optional[bool]:
    return await _classify_agent_intent_fast_impl(prompt, omniroute_text_fn=omniroute_text)


async def classify_agent_intent(prompt: str) -> bool:
    return await _classify_agent_intent_impl(prompt, omniroute_text_fn=omniroute_text)


async def classify_media_mode(prompt: str, filename: str = "") -> str:
    return await _classify_media_mode_impl(prompt, filename=filename, omniroute_text_fn=omniroute_text)
