"""Telegram sending helpers: flood-control retries, Rich Messages, progress bars, status callbacks."""

import asyncio
import logging
import random
import re
import time
from typing import Optional

from aiogram import types
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import InputRichMessage

from handlers.formatting import (
    _clean_plain_reply,
    _md_to_html,
    _sanitize_regular_html,
    _sanitize_rich_html,
    format_telegram_html,
)
from state import chat_members_cache

logger = logging.getLogger(__name__)


def reply_kwargs_for_thread(thread_id) -> dict:
    return {'message_thread_id': thread_id} if thread_id else {}


def reply_kwargs_for_message(message: types.Message) -> dict:
    if message.chat.is_forum and message.message_thread_id:
        return {'message_thread_id': message.message_thread_id}
    return {}


async def safe_send(coro_func, *args, **kwargs):
    last_error = None
    for _ in range(3):
        try:
            return await coro_func(*args, **kwargs)
        except Exception as e:
            last_error = e
            err_str = str(e).lower()
            if "retry after" in err_str or "flood" in err_str or "too many requests" in err_str:
                secs_match = re.search(r'retry after (\d+)', err_str)
                secs = int(secs_match.group(1)) if secs_match else 10
                logging.warning(f"Telegram Flood Control hit. Waiting {secs}s before retry...")
                await asyncio.sleep(secs)
            else:
                raise
    assert last_error is not None
    raise last_error


async def edit_or_send(bot, chat_id: int, msg_id: Optional[int], text: str, kb=None, thread_id=None) -> Optional[int]:
    if msg_id:
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=msg_id,
                text=text,
                reply_markup=kb,
                parse_mode='HTML',
            )
            return msg_id
        except Exception as e:
            logger.debug("edit_or_send edit fallback (chat=%s msg=%s): %s", chat_id, msg_id, e)
    sent = await safe_send(
        bot.send_message,
        chat_id=chat_id,
        text=text,
        reply_markup=kb,
        parse_mode='HTML',
        **reply_kwargs_for_thread(thread_id),
    )
    return sent.message_id if sent else msg_id


async def _download_message_photo(bot, message: types.Message):
    if not message or not message.photo:
        return None
    try:
        file_info = await bot.get_file(message.photo[-1].file_id)
        downloaded = await bot.download_file(file_info.file_path)
        return downloaded.read()
    except Exception as e:
        logger.warning(f'Ошибка скачивания фото сообщения: {e}')
        return None


def _track_user(message: types.Message):
    if message.from_user and message.chat.type != 'private':
        cid = message.chat.id
        uid = message.from_user.id
        if cid not in chat_members_cache:
            chat_members_cache[cid] = {}
        chat_members_cache[cid][uid] = (message.from_user.first_name or 'Аноним', message.from_user.username)


async def send_rich_message(bot, chat_id: int, text: str, **kwargs):
    """Send sanitized Rich HTML with regular HTML and plain-text fallbacks."""
    text = _md_to_html(text)
    safe_kwargs = {
        key: value
        for key, value in kwargs.items()
        if key in ("message_thread_id", "reply_parameters", "reply_markup") and value is not None
    }
    rich_html = _sanitize_rich_html(text)
    try:
        return await bot.send_rich_message(
            chat_id=chat_id,
            rich_message=InputRichMessage(html=rich_html),
            **safe_kwargs,
        )
    except Exception as e:
        logger.warning(f"sendRichMessage failed: {type(e).__name__}: {e}")

    regular_html = _sanitize_regular_html(rich_html)
    if len(regular_html) <= 4000:
        try:
            return await bot.send_message(
                chat_id=chat_id,
                text=regular_html,
                parse_mode="HTML",
                **safe_kwargs,
            )
        except Exception as e:
            logger.warning(f"sendMessage HTML fallback failed: {type(e).__name__}: {e}")

    plain_text = _clean_plain_reply(regular_html) or " "
    chunks = [plain_text[index:index + 4000] for index in range(0, len(plain_text), 4000)]
    last_message = None
    for index, chunk in enumerate(chunks):
        chunk_kwargs = {"message_thread_id": safe_kwargs["message_thread_id"]} if "message_thread_id" in safe_kwargs else {}
        if index == 0 and "reply_parameters" in safe_kwargs:
            chunk_kwargs["reply_parameters"] = safe_kwargs["reply_parameters"]
        if index == len(chunks) - 1 and "reply_markup" in safe_kwargs:
            chunk_kwargs["reply_markup"] = safe_kwargs["reply_markup"]
        try:
            last_message = await safe_send(
                bot.send_message,
                chat_id=chat_id,
                text=chunk,
                parse_mode=None,
                **chunk_kwargs,
            )
        except Exception as e:
            logger.error(f"sendMessage plain fallback failed on chunk {index + 1}/{len(chunks)}: {type(e).__name__}: {e}", exc_info=True)
            return None
    return last_message


async def reply_formatted(message: types.Message, text: str, reply_kwargs: dict | None = None):
    """Reply to a Telegram message with Markdown/HTML rendered via Rich Message or HTML fallback."""
    rk = dict(reply_kwargs or {})
    bot = getattr(message, "bot", None)
    msg_id = getattr(message, "message_id", None)
    if bot is not None and callable(getattr(bot, "send_rich_message", None)) and msg_id is not None:
        sent = await send_rich_message(
            bot,
            chat_id=message.chat.id,
            text=text,
            message_thread_id=rk.get("message_thread_id"),
            reply_parameters={"message_id": msg_id, "allow_sending_without_reply": True},
        )
        if sent is not None:
            return sent
    formatted = format_telegram_html(text)
    if len(formatted) <= 4000:
        try:
            return await safe_send(message.reply, formatted, parse_mode="HTML", **rk)
        except Exception as e:
            logger.warning(f"reply_formatted HTML failed: {type(e).__name__}: {e}")
    plain = _clean_plain_reply(formatted) or " "
    last = None
    for idx in range(0, len(plain), 4000):
        last = await safe_send(message.reply, plain[idx:idx + 4000], **rk)
    return last


async def run_progress_bar(bot, chat_id: int, message_id: int, model_label: str, state_data: dict = None):
    bar_len = 10
    start = asyncio.get_running_loop().time()
    pos = 0
    while True:
        elapsed = int(asyncio.get_running_loop().time() - start)
        time_str = f'00:{elapsed:02d}' if elapsed < 60 else f'{elapsed // 60}:{elapsed % 60:02d}'
        filled = pos % bar_len
        bar = '■' * filled + '□' * (bar_len - filled)
        status_info = f"\n{state_data['status']}" if state_data and state_data.get('status') else ""
        text = f'Генерация...\n[{bar}]\nПрошло: {time_str}\nМодель: {model_label}{status_info}'
        try:
            await bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text)
        except Exception as e:
            logger.warning(f'Ошибка обновления прогресс-бара: {e}')
        await asyncio.sleep(random.uniform(3.5, 5.5))
        pos += 1


def make_status_cb(thinking_msg, *, min_interval=1.5, parse_mode='HTML'):
    """Factory: returns an async status callback that edits thinking_msg with throttling."""
    last_edit = 0.0
    last_text = ''

    async def _status_cb(text: str):
        nonlocal last_edit, last_text
        now = time.monotonic()
        if text == last_text or now - last_edit < min_interval:
            return
        try:
            await thinking_msg.edit_text(text, parse_mode=parse_mode)
            last_edit = time.monotonic()
            last_text = text
        except TelegramRetryAfter as e:
            last_edit = time.monotonic() + float(getattr(e, 'retry_after', 3) or 3)
        except Exception:
            if parse_mode:
                try:
                    await thinking_msg.edit_text(re.sub(r'<[^>]+>', '', text))
                except Exception as plain_err:
                    logger.debug("status_cb plain fallback failed: %s", plain_err)

    return _status_cb
