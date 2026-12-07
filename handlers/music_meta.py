"""Post-generation Suno metadata wizard (title, artist, ID3 lyrics) and delivery.

Extracted from ``handlers/music.py``. Runtime state (``_suno_meta``) and
helpers (``safe_send``, ``_send_lyrics``) are looked up on ``handlers.music``
so existing unit-test patches remain intact.
"""

import asyncio
import logging
from html import escape

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile

from config import SUNO_LYRICS_MAX_CHARS
from database.suno import save_suno_track
from handlers.music_studio_ui import track_compact_keyboard
from handlers.music_ui import (
    _cut,
    _fmt_duration,
    suno_meta_keyboard as _suno_meta_keyboard,
    suno_meta_text,
    tg_icon,
    track_tags_keyboard,
)
from handlers.tg_send import reply_kwargs_for_thread as _reply_kwargs
from services.audio_metadata import embed_audio_metadata

logger = logging.getLogger(__name__)
music_meta_router = Router()


class SunoMetaState(StatesGroup):
    title = State()
    author = State()
    lyrics = State()


_META_PROMPTS = {
    'title': (
        f"{tg_icon('pencil', '✎')} <b>Название трека</b>\n\n"
        'Пришли новое название.\n'
        'Одно — для обоих вариантов, два через <code>|</code> — раздельно.\n'
        '<i>/cancel — отменить</i>'
    ),
    'author': (
        f"{tg_icon('pencil', '✎')} <b>Имя автора</b>\n\n"
        'Пришли имя исполнителя.\n'
        'Одно — для обоих вариантов, два через <code>|</code> — раздельно.\n'
        '<i>/cancel — отменить</i>'
    ),
    'lyrics': (
        f"{tg_icon('pencil', '✎')} <b>Текст песни (теги USLT)</b>\n\n"
        'Пришли текст одним сообщением — запишется прямо в ID3-метаданные MP3.\n'
        '<i>/cancel — отменить</i>'
    ),
}
_META_STATES = {
    'title': SunoMetaState.title,
    'author': SunoMetaState.author,
    'lyrics': SunoMetaState.lyrics,
}
_META_NEXT = {'title': 'author', 'author': 'lyrics', 'lyrics': None}


def _split_meta_values(text: str, limit: int = 64) -> list[str]:
    values = [part.strip() for part in (text or '').split('|') if part.strip()]
    return [value[:limit] for value in values[:2]]


def _meta_value(values: list[str] | None, idx: int, fallback: str) -> str:
    if not values:
        return fallback
    return values[0] if len(values) == 1 else values[min(idx, len(values) - 1)]


async def _edit_suno_meta_message(bot, meta: dict, text: str, keyboard=None) -> None:
    import handlers.music as _m

    try:
        await bot.edit_message_text(
            chat_id=meta['chat_id'], message_id=meta.get('msg_id'),
            text=text, reply_markup=keyboard, parse_mode='HTML',
        )
    except Exception:
        sent = await _m.safe_send(
            bot.send_message, chat_id=meta['chat_id'], text=text,
            reply_markup=keyboard, parse_mode='HTML',
            **_reply_kwargs(meta.get('thread_id')),
        )
        if sent:
            meta['msg_id'] = sent.message_id


async def _ask_suno_meta(bot, meta: dict, field: str) -> None:
    meta['stage'] = field
    await _edit_suno_meta_message(
        bot, meta, suno_meta_text(meta, field),
        _suno_meta_keyboard(meta['request_id'], field),
    )


async def _send_suno_result(bot, meta: dict, state: FSMContext) -> None:
    """Send the two tracks and lyrics only after the metadata wizard."""
    import handlers.music as _m

    _m._suno_meta.pop(meta['request_id'], None)
    await state.clear()
    try:
        await bot.delete_message(chat_id=meta['chat_id'], message_id=meta.get('msg_id'))
    except Exception:
        pass

    reply_kwargs = _reply_kwargs(meta.get('thread_id'))
    titles = meta.get('titles')
    authors = meta.get('authors')
    lyrics_override = meta.get('lyrics')
    sent_lyrics: set[str] = set()

    for idx, track in enumerate(meta['tracks'], 1):
        title = _meta_value(titles, idx - 1, track.get('title') or f'Suno {idx}')
        performer = _meta_value(authors, idx - 1, 'Suno')
        lyrics = lyrics_override if lyrics_override is not None else (track.get('prompt') or '').strip()
        tagged_audio = embed_audio_metadata(
            track['audio'],
            title=title,
            artist=performer,
            lyrics=lyrics,
        )
        if tagged_audio is not track['audio']:
            logger.info(f"Suno track {idx}: ID3 title/artist/lyrics embedded")

        parts = [f"<b>{escape(title)}</b>"]
        meta_parts = []
        if track.get('duration'):
            meta_parts.append(f"<code>{_fmt_duration(int(float(track['duration'])))}</code>")
        meta_parts.append(escape(str(meta.get('label') or 'Suno')))
        parts.append(' · '.join(meta_parts))
        if track.get('tags'):
            parts.append(f"<i>{escape(_cut(str(track['tags']), 220))}</i>")

        track_db_id = None
        if track.get('task_id') and track.get('id'):
            try:
                track_db_id = await save_suno_track(
                    meta['user_id'], meta['chat_id'],
                    str(track['task_id']), str(track['id']),
                    title=title, tags=str(track.get('tags') or ''),
                    duration=float(track.get('duration') or 0),
                    model=str(meta.get('model_id') or 'V6'),
                    prompt=lyrics, audio_url=str(track.get('audio_url') or ''),
                )
            except Exception as db_err:
                logger.warning(f"Suno track DB save failed: {db_err}")

        kwargs = {}
        if track.get('cover'):
            kwargs['thumbnail'] = BufferedInputFile(track['cover'], filename='cover.jpg')
        tags_kb = (
            track_compact_keyboard(track_db_id, track.get('tags', ''))
            if track_db_id
            else track_tags_keyboard(track.get('tags', ''))
        )
        if tags_kb:
            kwargs['reply_markup'] = tags_kb
        try:
            await _m.safe_send(
                bot.send_audio,
                chat_id=meta['chat_id'],
                audio=BufferedInputFile(tagged_audio, filename=f"suno_{meta['request_id']}_{idx}.mp3"),
                caption='\n'.join(parts)[:1020],
                title=title[:64],
                performer=performer[:64],
                parse_mode='HTML',
                **kwargs,
                **reply_kwargs,
            )
        except Exception as e:
            logger.warning(f"Suno track {idx} send failed: {type(e).__name__}: {e}")
            await _m.safe_send(
                bot.send_message, chat_id=meta['chat_id'],
                text=f'Не удалось отправить трек {idx}.', **reply_kwargs,
            )

        if lyrics and lyrics not in sent_lyrics:
            lyrics_title = titles[0] if titles else (track.get('title') or f'Suno {idx}')
            await _m._send_lyrics(bot, meta['chat_id'], meta.get('thread_id'), lyrics_title, lyrics)
            sent_lyrics.add(lyrics)


async def _cancel_suno_meta(message: types.Message, state: FSMContext, meta: dict) -> None:
    import handlers.music as _m

    _m._suno_meta.pop(meta['request_id'], None)
    await state.clear()
    await _edit_suno_meta_message(message.bot, meta, 'Изменение метаданных отменено.')


async def _expire_suno_meta(request_id: str, seconds: int = 1800) -> None:
    import handlers.music as _m

    await asyncio.sleep(seconds)
    _m._suno_meta.pop(request_id, None)


async def _suno_meta_input(message: types.Message, state: FSMContext, field: str) -> None:
    import handlers.music as _m

    data = await state.get_data()
    meta = _m._suno_meta.get(data.get('suno_meta_id'))
    if not meta or meta.get('user_id') != message.from_user.id:
        await state.clear()
        await message.reply('Запрос на изменение метаданных устарел.')
        return
    text = (message.text or '').strip()
    if text.lower() == '/cancel':
        await _cancel_suno_meta(message, state, meta)
        return
    if field in ('title', 'author'):
        values = _split_meta_values(text)
        if not values:
            await _edit_suno_meta_message(message.bot, meta, _META_PROMPTS[field])
            return
        meta['titles' if field == 'title' else 'authors'] = values
        await state.clear()
        await _ask_suno_meta(message.bot, meta, _META_NEXT[field])
        return
    if not text:
        await _edit_suno_meta_message(message.bot, meta, _META_PROMPTS[field])
        return
    if len(text) > SUNO_LYRICS_MAX_CHARS:
        await _edit_suno_meta_message(
            message.bot, meta,
            f'Текст слишком длинный: максимум {SUNO_LYRICS_MAX_CHARS} символов.',
        )
        return
    meta['lyrics'] = text
    await _send_suno_result(message.bot, meta, state)


@music_meta_router.message(SunoMetaState.title)
async def suno_meta_title_input(message: types.Message, state: FSMContext):
    await _suno_meta_input(message, state, 'title')


@music_meta_router.message(SunoMetaState.author)
async def suno_meta_author_input(message: types.Message, state: FSMContext):
    await _suno_meta_input(message, state, 'author')


@music_meta_router.message(SunoMetaState.lyrics)
async def suno_meta_lyrics_input(message: types.Message, state: FSMContext):
    await _suno_meta_input(message, state, 'lyrics')


@music_meta_router.callback_query(F.data.startswith("sunometa:"))
async def music_suno_meta_callback(callback: types.CallbackQuery, state: FSMContext):
    import handlers.music as _m

    parts = callback.data.split(':', 3)
    if len(parts) != 4:
        await callback.answer('Некорректная кнопка.', show_alert=True)
        return
    _, request_id, field, action = parts
    meta = _m._suno_meta.get(request_id)
    if not meta or meta.get('user_id') != callback.from_user.id:
        await callback.answer('Запрос устарел.', show_alert=True)
        return
    if field not in _META_STATES or meta.get('stage') != field:
        await callback.answer('Этот шаг уже пройден.', show_alert=True)
        return
    if action not in ('edit', 'keep', 'skip'):
        await callback.answer('Некорректная кнопка.', show_alert=True)
        return
    await callback.answer()
    if action == 'skip':
        await _send_suno_result(callback.message.bot, meta, state)
        return
    if action == 'edit':
        await state.set_state(_META_STATES[field])
        await state.update_data(suno_meta_id=request_id)
        await _edit_suno_meta_message(callback.message.bot, meta, _META_PROMPTS[field])
        return
    if field == 'title':
        meta['titles'] = None
        await _ask_suno_meta(callback.message.bot, meta, 'author')
    elif field == 'author':
        meta['authors'] = None
        await _ask_suno_meta(callback.message.bot, meta, 'lyrics')
    else:
        await _send_suno_result(callback.message.bot, meta, state)
