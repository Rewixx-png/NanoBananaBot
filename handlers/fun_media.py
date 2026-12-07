"""Random chat stickers & GIFs with TTL throttling."""

import logging
import os
import random
import secrets
import time

from aiogram import types
from aiogram.types import FSInputFile

from config import (
    KIRIESHKI_STICKER_CHANCE,
    KIRIESHKI_STICKER_SET,
    PERMA_STICKER_CHANCE,
    PERMA_STICKER_SET,
    RANDOM_GIF_CHANCE,
    RANDOM_GIF_DIR,
    RANDOM_MEDIA_MIN_INTERVAL,
    STICKER_CACHE_TTL,
    STICKER_CHAT_ID,
)
from handlers.tg_send import safe_send
from state import TTLDict, register_ttl_store

_KIRIESHKI_CHAT_ID = STICKER_CHAT_ID
_KIRIESHKI_STICKER_SET = KIRIESHKI_STICKER_SET
_KIRIESHKI_STICKER_CHANCE = KIRIESHKI_STICKER_CHANCE
_PERMA_STICKER_SET = PERMA_STICKER_SET
_PERMA_STICKER_CHANCE = PERMA_STICKER_CHANCE
_RANDOM_GIF_CHANCE = RANDOM_GIF_CHANCE
_KIRIESHKI_STICKER_CACHE_TTL = STICKER_CACHE_TTL
_sticker_caches: dict[str, dict] = {
    'kirieshki': {'ids': [], 'ts': 0.0},
    'perma':    {'ids': [], 'ts': 0.0},
}
_RANDOM_MEDIA_MIN_INTERVAL = RANDOM_MEDIA_MIN_INTERVAL
_random_media_last_ts_by_chat: dict[int, float] = register_ttl_store(TTLDict(ttl=3600, max_size=500))


def _discover_random_gif_paths() -> list[str]:
    if not RANDOM_GIF_DIR or not os.path.isdir(RANDOM_GIF_DIR):
        return []
    return sorted(
        os.path.join(RANDOM_GIF_DIR, name)
        for name in os.listdir(RANDOM_GIF_DIR)
        if name.lower().endswith(('.mp4', '.gif', '.webm'))
    )


async def _send_sticker_from_cache(message: types.Message, cache_key: str, sticker_set_name: str) -> bool:
    cache = _sticker_caches[cache_key]
    if message.chat.id != _KIRIESHKI_CHAT_ID:
        return False
    bot = message.bot
    if bot is None:
        return False
    try:
        now = time.monotonic()
        if not cache['ids'] or now - cache['ts'] > _KIRIESHKI_STICKER_CACHE_TTL:
            sticker_set = await bot.get_sticker_set(name=sticker_set_name)
            cache['ids'] = [sticker.file_id for sticker in sticker_set.stickers if sticker.file_id]
            cache['ts'] = now
        if cache['ids']:
            sent = await safe_send(message.reply_sticker, sticker=random.choice(cache['ids']))
            return bool(sent)
    except Exception as e:
        logging.warning(f'{cache_key} sticker reply failed: {type(e).__name__}: {e}')
    return False


async def _send_kirieshki_sticker(message: types.Message) -> bool:
    return await _send_sticker_from_cache(message, 'kirieshki', _KIRIESHKI_STICKER_SET)


async def _send_perma_sticker(message: types.Message) -> bool:
    return await _send_sticker_from_cache(message, 'perma', _PERMA_STICKER_SET)


async def _send_random_gif(message: types.Message) -> bool:
    if not _KIRIESHKI_CHAT_ID or message.chat.id != _KIRIESHKI_CHAT_ID:
        return False
    gif_paths = _discover_random_gif_paths()
    if not gif_paths:
        return False
    path = random.choice(gif_paths)
    try:
        sent = await safe_send(message.reply_animation, animation=FSInputFile(path))
        return bool(sent)
    except Exception as e:
        logging.warning(f'Random gif reply failed: {type(e).__name__}: {e}')
    return False


async def _maybe_send_random_chat_media(message: types.Message):
    if not _KIRIESHKI_CHAT_ID or message.chat.id != _KIRIESHKI_CHAT_ID:
        return
    now = time.monotonic()
    if now - _random_media_last_ts_by_chat.get(message.chat.id, 0.0) < _RANDOM_MEDIA_MIN_INTERVAL:
        return
    roll = secrets.randbelow(10_000) / 10_000.0
    sticker_threshold = _KIRIESHKI_STICKER_CHANCE
    perma_sticker_threshold = sticker_threshold + _PERMA_STICKER_CHANCE
    gif_threshold = perma_sticker_threshold + _RANDOM_GIF_CHANCE
    sent = False
    if roll < sticker_threshold:
        sent = await _send_kirieshki_sticker(message)
    elif roll < perma_sticker_threshold:
        sent = await _send_perma_sticker(message)
    elif roll < gif_threshold:
        sent = await _send_random_gif(message)
    if sent:
        _random_media_last_ts_by_chat[message.chat.id] = now
