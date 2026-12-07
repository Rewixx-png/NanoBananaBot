"""Suno Studio Audio Actions (Cover, Extend, Add Instrumental/Vocals, Mashup, Replace) & media upload.

Extracted from ``handlers/music_studio.py`` for modularity.
"""

import re
from typing import Any, Optional

from aiogram import F, types
from aiogram.types import InlineKeyboardMarkup

from database.suno import get_suno_personas, get_suno_voices
from handlers.music_studio import (
    _deliver_suno_tracks,
    _edit_or_send,
    _new_sid,
    _run_with_progress,
    _studio_awaiting,
    _studio_sessions,
    music_studio_router,
)
from handlers.music_studio_ui import studio_action_keyboard, studio_action_text
from handlers.music_ui import _cut, ui_button
from services.suno_service import (
    add_instrumental_suno,
    add_vocals_suno,
    extend_suno,
    mashup_suno,
    replace_section_suno,
    upload_cover_suno,
    upload_extend_suno,
    upload_file_base64,
    upload_file_stream,
    upload_file_url,
)

_ACTION_INPUT_HINTS = {
    'upload': "Пришли аудиофайл, голосовое, документ (.mp3/.wav/.ogg) или прямую HTTP(S)-ссылку.",
    'style': "Пришли стиль / теги (до 1000 символов).",
    'lyrics': "Пришли текст песни (до 5000 символов).",
    'title': "Пришли название трека (до 80 символов).",
    'neg': "Пришли стили/инструменты, которые нужно исключить.",
    'continue_at': "Пришли секунду старта продления (например <code>95</code> или <code>1:35</code>).",
    'infill_range': "Пришли интервал замены в секундах (минимум 10 сек), например: <code>15 35</code> или <code>0:15-0:35</code>.",
    'prompt': "Пришли новый текст только для заменяемого фрагмента.",
    'full_lyrics': "Пришли полный текст всей песни с учётом замены.",
}


def _parse_seconds(raw: str) -> Optional[float]:
    s = (raw or '').strip().replace(',', '.')
    if ':' in s:
        parts = s.split(':')
        if len(parts) == 2:
            try:
                return int(parts[0]) * 60 + float(parts[1])
            except ValueError:
                return None
    try:
        return float(s)
    except ValueError:
        return None


async def _extract_and_upload_media(
    message: types.Message,
    *,
    accept: tuple[str, ...] = ('audio', 'voice', 'document', 'url'),
    use_base64_small: bool = False,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Extract media or URL from a Telegram message and upload to Suno File Upload API.

    Returns ``(download_url, display_label, error)``.
    """
    text = (message.text or message.caption or '').strip()
    if 'url' in accept and re.match(r'^https?://\S+$', text):
        url = text.split()[0]
        info, _ = await upload_file_url(url, upload_path='suno/uploads')
        if info and info.get('downloadUrl'):
            return info['downloadUrl'], info.get('fileName') or url.rsplit('/', 1)[-1][:40], None
        # Fall back to direct URL if remote host blocked re-upload
        return url, url.rsplit('/', 1)[-1][:40] or 'URL', None

    file_id = None
    filename = 'file.bin'
    mime = None

    if 'audio' in accept and message.audio:
        file_id = message.audio.file_id
        filename = message.audio.file_name or 'audio.mp3'
        mime = message.audio.mime_type or 'audio/mpeg'
    elif 'voice' in accept and message.voice:
        file_id = message.voice.file_id
        filename = 'voice.ogg'
        mime = message.voice.mime_type or 'audio/ogg'
    elif 'video' in accept and message.video:
        file_id = message.video.file_id
        filename = message.video.file_name or 'video.mp4'
        mime = message.video.mime_type or 'video/mp4'
    elif 'photo' in accept and message.photo:
        ph = message.photo[-1]
        file_id = ph.file_id
        filename = 'image.jpg'
        mime = 'image/jpeg'
    elif 'document' in accept and message.document:
        file_id = message.document.file_id
        filename = message.document.file_name or 'file.bin'
        mime = message.document.mime_type or 'application/octet-stream'

    if not file_id:
        return None, None, 'Пришли подходящий файл или прямую HTTP(S)-ссылку.'

    try:
        file_info = await message.bot.get_file(file_id)
        downloaded = await message.bot.download_file(file_info.file_path)
        raw = downloaded.read()
    except Exception as e:
        return None, None, f'Не удалось скачать файл из Telegram: {type(e).__name__}: {e}'

    if use_base64_small and len(raw) <= 1_500_000:
        info, err = await upload_file_base64(raw, filename, upload_path='suno/uploads', mime_type=mime)
    else:
        info, err = await upload_file_stream(raw, filename, upload_path='suno/uploads')
    if err or not info:
        return None, None, err or 'Не удалось загрузить файл на сервер Suno.'
    return info['downloadUrl'], filename, None


def create_action_session(
    kind: str,
    user_id: int,
    chat_id: int,
    msg_id: int,
    thread_id=None,
    **extra,
) -> tuple[str, dict]:
    sid = _new_sid()
    sess = {
        'kind': kind, 'user_id': user_id, 'chat_id': chat_id, 'msg_id': msg_id,
        'thread_id': thread_id, 'model': 'V6', 'instrumental': False,
        'style': '', 'lyrics': '', 'title': '', 'neg': '',
        'upload_url': '', 'urls': [], 'source_label': '',
        'task_id': '', 'audio_id': '', 'track_db_id': None,
        'continue_at': None, 'infill_start': None, 'infill_end': None,
        'prompt': '', 'full_lyrics': '', 'persona_id': '',
        'persona_model': 'style_persona', 'persona_label': '',
        **extra,
    }
    _studio_sessions[sid] = sess
    return sid, sess


@music_studio_router.callback_query(F.data.startswith("ss:act:"))
async def ss_audio_action_open(callback: types.CallbackQuery):
    kind = callback.data.split(':', 2)[2]
    await callback.answer()
    thread_id = callback.message.message_thread_id if callback.message.chat.is_forum else None
    sid, sess = create_action_session(
        kind, callback.from_user.id, callback.message.chat.id, callback.message.message_id, thread_id
    )
    await _edit_or_send(
        callback.bot, sess['chat_id'], sess['msg_id'],
        studio_action_text(sid, sess), studio_action_keyboard(sid, sess),
    )


async def _action_show_persona_picker(callback: types.CallbackQuery, sid: str, sess: dict) -> None:
    await callback.answer()
    personas = await get_suno_personas(sess['user_id'])
    voices = await get_suno_voices(sess['user_id'])
    rows = []
    if sess.get('persona_id'):
        rows.append([ui_button("Убрать персону/голос", callback_data=f"ssa:setp:{sid}:clear", style="danger")])
    for v in voices[:6]:
        rows.append([ui_button(f"Голос · {_cut(v['name'], 26)}", callback_data=f"ssa:setp:{sid}:v:{v['id']}")])
    for p in personas[:6]:
        rows.append([ui_button(f"Персона · {_cut(p['name'], 26)}", callback_data=f"ssa:setp:{sid}:p:{p['id']}")])
    rows.append([ui_button("← Назад", callback_data=f"ssa:back:{sid}")])
    msg = (
        "Выбери персону стиля или обученный голос:"
        if (personas or voices) else
        "У тебя пока нет сохранённых персон и голосов. Создай их в разделе «Голоса и персоны»."
    )
    await _edit_or_send(callback.bot, sess['chat_id'], sess['msg_id'], msg, InlineKeyboardMarkup(inline_keyboard=rows))


async def _action_apply_persona(callback: types.CallbackQuery, sid: str, sess: dict) -> None:
    sub = callback.data.split(':', 5)
    if sub[3] == 'clear':
        sess['persona_id'] = ''
        sess['persona_label'] = ''
    elif sub[3] == 'v':
        voices = await get_suno_voices(sess['user_id'])
        v = next((x for x in voices if str(x['id']) == sub[4]), None)
        if v:
            sess['persona_id'] = v['voice_id']
            sess['persona_model'] = 'voice_persona'
            sess['persona_label'] = f"Голос: {v['name']}"
    elif sub[3] == 'p':
        personas = await get_suno_personas(sess['user_id'])
        p = next((x for x in personas if str(x['id']) == sub[4]), None)
        if p:
            sess['persona_id'] = p['persona_id']
            sess['persona_model'] = 'style_persona'
            sess['persona_label'] = f"Персона: {p['name']}"
    await callback.answer()
    await _edit_or_send(
        callback.bot, sess['chat_id'], sess['msg_id'],
        studio_action_text(sid, sess), studio_action_keyboard(sid, sess),
    )


def _validate_action_session(sess: dict) -> Optional[str]:
    kind = sess['kind']
    if kind == 'mashup' and len(sess.get('urls') or []) < 2:
        return "Нужно загрузить 2 аудиофайла."
    if kind in ('uextend', 'addinst', 'addvoc') and not sess.get('upload_url'):
        return "Сначала загрузи аудио или ссылку."
    if kind in ('ucover', 'replace') and not (sess.get('upload_url') or (sess.get('task_id') and sess.get('audio_id'))):
        return "Нужен исходный трек или загруженный файл."
    if kind == 'replace':
        if sess.get('infill_start') is None or sess.get('infill_end') is None:
            return "Задай интервал замены (минимум 10 сек)."
        if not (sess.get('prompt') or '').strip():
            return "Задай текст заменяемого фрагмента."
    return None


def _build_action_coro(sess: dict, cfg: dict[str, Any], cb, ev):
    kind = sess['kind']
    if kind == 'extend':
        return extend_suno(
            sess['audio_id'], task_id=sess.get('task_id', ''), model_key=sess['model'],
            cfg=cfg, status_cb=cb, cancel_event=ev,
        )
    if kind == 'ucover':
        return upload_cover_suno(
            upload_url=sess.get('upload_url', ''), task_id=sess.get('task_id', ''),
            audio_id=sess.get('audio_id', ''), model_key=sess['model'],
            cfg=cfg, status_cb=cb, cancel_event=ev,
        )
    if kind == 'uextend':
        return upload_extend_suno(
            sess['upload_url'], model_key=sess['model'], cfg=cfg, status_cb=cb, cancel_event=ev,
        )
    if kind == 'addinst':
        return add_instrumental_suno(
            sess['upload_url'], sess.get('title') or 'Instrumental',
            sess.get('style') or 'pop, clean mix', sess.get('neg') or 'noise',
            model_key=sess['model'], cfg=cfg, status_cb=cb, cancel_event=ev,
        )
    if kind == 'addvoc':
        return add_vocals_suno(
            sess['upload_url'], sess.get('title') or 'Vocal Mix',
            sess.get('style') or 'pop, expressive vocal', sess.get('neg') or 'noise',
            lyrics=sess.get('lyrics', ''), model_key=sess['model'],
            cfg=cfg, status_cb=cb, cancel_event=ev,
        )
    if kind == 'mashup':
        return mashup_suno(
            sess['urls'], model_key=sess['model'], cfg=cfg, status_cb=cb, cancel_event=ev,
        )
    return replace_section_suno(
        infill_start_s=sess['infill_start'], infill_end_s=sess['infill_end'],
        prompt=sess.get('prompt', ''), full_lyrics=sess.get('full_lyrics') or sess.get('prompt', ''),
        tags=sess.get('style') or 'pop', title=sess.get('title') or 'Edited',
        task_id=sess.get('task_id', ''), audio_id=sess.get('audio_id', ''),
        upload_url=sess.get('upload_url', ''), model_key=sess['model'],
        cfg=cfg, status_cb=cb, cancel_event=ev,
    )


async def _action_run(callback: types.CallbackQuery, sess: dict) -> None:
    validation_err = _validate_action_session(sess)
    if validation_err:
        await callback.answer(validation_err, show_alert=True)
        return

    await callback.answer()
    cfg = {
        'instrumental': '1' if sess.get('instrumental') else '0',
        'style': sess.get('style', ''),
        'lyrics': sess.get('lyrics', ''),
        'title': sess.get('title', ''),
        'neg': sess.get('neg', ''),
        'continue_at': sess.get('continue_at'),
        'persona_id': sess.get('persona_id', ''),
        'persona_model': sess.get('persona_model', 'style_persona'),
    }

    tracks, _, _, mid = await _run_with_progress(
        callback.bot, sess['chat_id'], sess['msg_id'], sess['user_id'],
        f"Suno · {sess['kind']}",
        lambda cb, ev: _build_action_coro(sess, cfg, cb, ev),
        sess.get('thread_id'),
    )
    if tracks:
        try:
            await callback.bot.delete_message(sess['chat_id'], mid)
        except Exception:
            pass
        await _deliver_suno_tracks(
            callback.bot, sess['chat_id'], sess['user_id'], tracks,
            label=f"Suno {sess['model']}", model=sess['model'], thread_id=sess.get('thread_id'),
        )


@music_studio_router.callback_query(F.data.startswith("ssa:"))
async def ss_action_cb(callback: types.CallbackQuery):
    parts = callback.data.split(':', 4)
    action, sid = parts[1], parts[2]
    sess = _studio_sessions.get(sid)
    if not sess or sess.get('user_id') != callback.from_user.id:
        await callback.answer("Сессия устарела.", show_alert=True)
        return

    if action == 'set' and len(parts) == 5:
        field, val = parts[3], parts[4]
        sess[field] = (val == '1') if field == 'instrumental' else val
        await callback.answer()
        await _edit_or_send(
            callback.bot, sess['chat_id'], sess['msg_id'],
            studio_action_text(sid, sess), studio_action_keyboard(sid, sess),
        )
        return

    if action == 'back':
        _studio_awaiting.pop((sess['chat_id'], sess['user_id']), None)
        await callback.answer()
        await _edit_or_send(
            callback.bot, sess['chat_id'], sess['msg_id'],
            studio_action_text(sid, sess), studio_action_keyboard(sid, sess),
        )
        return

    if action == 'persona':
        await _action_show_persona_picker(callback, sid, sess)
        return

    if action == 'setp':
        await _action_apply_persona(callback, sid, sess)
        return

    if action == 'inp' and len(parts) == 4:
        field = parts[3]
        await callback.answer()
        _studio_awaiting[(sess['chat_id'], sess['user_id'])] = {
            'mode': 'action_field', 'sid': sid, 'field': field,
            'msg_id': sess['msg_id'], 'thread_id': sess.get('thread_id'),
        }
        kb = InlineKeyboardMarkup(inline_keyboard=[[ui_button("← Назад", callback_data=f"ssa:back:{sid}")]])
        await _edit_or_send(
            callback.bot, sess['chat_id'], sess['msg_id'],
            _ACTION_INPUT_HINTS.get(field, 'Пришли значение:'), kb,
        )
        return

    if action == 'run':
        await _action_run(callback, sess)
