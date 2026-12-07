"""Extra Suno /music settings callbacks: style boost, persona/voice picker, refs, lyrics buffer.

Extracted from ``handlers/music.py`` to keep the main /music flow concise.
"""

from aiogram import F, Router, types
from aiogram.types import InlineKeyboardMarkup

from database.suno import get_suno_personas, get_suno_voices
from handlers.music_studio import _studio_awaiting
from handlers.music_studio_ui import suno_refs_keyboard, suno_refs_text
from handlers.music_ui import (
    _cut,
    lyrics_collect_keyboard as _lyrics_collect_keyboard,
    lyrics_collect_text as _lyrics_collect_text,
    tg_icon,
    ui_button,
)
from services.suno_service import boost_music_style
from state import pending_suno_configs

music_suno_extras_router = Router()


@music_suno_extras_router.callback_query(F.data.startswith("sunoboost:"))
async def music_suno_boost_callback(callback: types.CallbackQuery):
    """Boost the current Suno style via POST /api/v1/style/generate."""
    import handlers.music as _m

    request_id = callback.data.split(':', 1)[1]
    d = pending_suno_configs.get(request_id)
    if not d or callback.from_user.id != d['user_id']:
        await callback.answer("Запрос устарел. Открой /music заново.", show_alert=True)
        return
    base = (d['cfg'].get('style') or d.get('prompt') or '').strip()
    if not base:
        await callback.answer("Сначала задай стиль или идею.", show_alert=True)
        return
    await callback.answer("Усиливаю стиль…")
    data, err = await boost_music_style(base)
    if err or not data or not (data.get('result') or '').strip():
        await callback.answer(f"Ошибка: {str(err or 'пусто')[:140]}", show_alert=True)
        return
    d['cfg']['style'] = str(data['result']).strip()[:1000]
    text, kb = _m._render_settings('suno', request_id)
    await _m._edit_or_send(callback.message.bot, d, request_id, text, kb)


@music_suno_extras_router.callback_query(F.data.startswith("sunopersona:"))
async def music_suno_persona_callback(callback: types.CallbackQuery):
    """Pick a saved style Persona or custom Suno Voice for this generation."""
    import handlers.music as _m

    request_id = callback.data.split(':', 1)[1]
    d = pending_suno_configs.get(request_id)
    if not d or callback.from_user.id != d['user_id']:
        await callback.answer("Запрос устарел.", show_alert=True)
        return
    await callback.answer()
    personas = await get_suno_personas(d['user_id'])
    voices = await get_suno_voices(d['user_id'])
    rows = []
    if d['cfg'].get('persona_id'):
        rows.append([ui_button("Убрать персону / голос", callback_data=f"sunosetp:{request_id}:clear", style="danger")])
    for v in voices[:6]:
        rows.append([ui_button(f"Голос · {_cut(v['name'], 26)}", callback_data=f"sunosetp:{request_id}:v:{v['id']}")])
    for p in personas[:6]:
        rows.append([ui_button(f"Персона · {_cut(p['name'], 26)}", callback_data=f"sunosetp:{request_id}:p:{p['id']}")])
    rows.append([ui_button("← Все настройки", callback_data=f"sunoall:{request_id}")])
    msg = (
        f"{tg_icon('microphone', '🎙')} <b>Выбор персоны или голоса</b>\n\nВыбери профиль:"
        if (personas or voices) else
        f"{tg_icon('microphone', '🎙')} <b>Персоны и голоса</b>\n\nПока пусто. Создай персону из готового трека или обучи голос в «Suno Студия»."
    )
    await _m._edit_or_send(callback.message.bot, d, request_id, msg, InlineKeyboardMarkup(inline_keyboard=rows))


@music_suno_extras_router.callback_query(F.data.startswith("sunosetp:"))
async def music_suno_set_persona_callback(callback: types.CallbackQuery):
    import handlers.music as _m

    parts = callback.data.split(':', 4)
    request_id = parts[1]
    d = pending_suno_configs.get(request_id)
    if not d or callback.from_user.id != d['user_id']:
        await callback.answer("Запрос устарел.", show_alert=True)
        return
    kind = parts[2]
    if kind == 'clear':
        d['cfg'].pop('persona_id', None)
        d['cfg'].pop('persona_model', None)
        d['cfg'].pop('persona_label', None)
    elif kind == 'v' and len(parts) >= 4:
        voices = await get_suno_voices(d['user_id'])
        v = next((x for x in voices if str(x['id']) == parts[3]), None)
        if v:
            d['cfg']['persona_id'] = v['voice_id']
            d['cfg']['persona_model'] = 'voice_persona'
            d['cfg']['persona_label'] = f"Голос: {v['name']}"
    elif kind == 'p' and len(parts) >= 4:
        personas = await get_suno_personas(d['user_id'])
        p = next((x for x in personas if str(x['id']) == parts[3]), None)
        if p:
            d['cfg']['persona_id'] = p['persona_id']
            d['cfg']['persona_model'] = 'style_persona'
            d['cfg']['persona_label'] = f"Персона: {p['name']}"
    await callback.answer()
    d['view'] = 'all'
    text, kb = _m._render_settings('suno', request_id)
    await _m._edit_or_send(callback.message.bot, d, request_id, text, kb)


@music_suno_extras_router.callback_query(F.data.startswith("sunorefs:"))
async def music_suno_refs_callback(callback: types.CallbackQuery):
    import handlers.music as _m

    request_id = callback.data.split(':', 1)[1]
    d = pending_suno_configs.get(request_id)
    if not d or callback.from_user.id != d['user_id']:
        await callback.answer("Запрос устарел.", show_alert=True)
        return
    _studio_awaiting.pop((d['chat_id'], d['user_id']), None)
    await callback.answer()
    await _m._edit_or_send(
        callback.message.bot, d, request_id,
        suno_refs_text(request_id, d), suno_refs_keyboard(request_id, d),
    )


@music_suno_extras_router.callback_query(F.data.startswith("sunoref:"))
async def music_suno_ref_add_callback(callback: types.CallbackQuery):
    import handlers.music as _m

    _, request_id, ref_kind = callback.data.split(':', 2)
    d = pending_suno_configs.get(request_id)
    if not d or callback.from_user.id != d['user_id']:
        await callback.answer("Запрос устарел.", show_alert=True)
        return
    await callback.answer()
    _studio_awaiting[(d['chat_id'], d['user_id'])] = {
        'mode': 'suno_ref_upload', 'request_id': request_id, 'ref_kind': ref_kind,
        'msg_id': d.get('msg_id'), 'thread_id': d.get('message_thread_id'),
    }
    hints = {
        'image': "Пришли фото (jpeg/png/webp/bmp, до 10 МБ) или прямую ссылку.",
        'video': "Пришли видео (mp4/mov/webm, до 100 МБ, до 241 сек) или ссылку.",
        'audio': "Пришли аудио/голосовое (6 сек – 30 мин) или ссылку.",
        'midi': "Пришли MIDI-файл (.mid/.midi, до 256 КБ) или ссылку.",
    }
    kb = InlineKeyboardMarkup(inline_keyboard=[[ui_button("← Референсы", callback_data=f"sunorefs:{request_id}")]])
    await _m._edit_or_send(
        callback.message.bot, d, request_id,
        f"{tg_icon('attachment', '📎')} <b>Референс ({ref_kind})</b>\n\n{hints.get(ref_kind, 'Пришли файл:')}",
        kb,
    )


@music_suno_extras_router.callback_query(F.data.startswith("sunorefclear:"))
async def music_suno_ref_clear_callback(callback: types.CallbackQuery):
    import handlers.music as _m

    request_id = callback.data.split(':', 1)[1]
    d = pending_suno_configs.get(request_id)
    if not d or callback.from_user.id != d['user_id']:
        await callback.answer("Запрос устарел.", show_alert=True)
        return
    for k in ('image_urls', 'video_urls', 'audio_urls', 'midi_urls'):
        d['cfg'].pop(k, None)
    d['cfg']['custom_mode'] = '1'
    await callback.answer("Референсы очищены")
    await _m._edit_or_send(
        callback.message.bot, d, request_id,
        suno_refs_text(request_id, d), suno_refs_keyboard(request_id, d),
    )


def _suno_lyrics_guard(callback: types.CallbackQuery):
    import handlers.music as _m

    request_id = callback.data.split(':', 1)[1]
    d = pending_suno_configs.get(request_id)
    if not d or callback.from_user.id != d['user_id']:
        return None, None, None
    wait = _m._suno_awaiting_input.get((d['chat_id'], d['user_id']))
    if not wait or not wait.get('multi'):
        return None, None, None
    return request_id, d, wait


@music_suno_extras_router.callback_query(F.data.startswith("sunolyrdone:"))
async def music_lyrics_done_callback(callback: types.CallbackQuery):
    import handlers.music as _m

    request_id, d, wait = _suno_lyrics_guard(callback)
    if not d:
        await callback.answer("Запрос устарел. Открой /music заново.", show_alert=True)
        return
    text = (wait.get('buffer') or '').strip()
    d['cfg']['lyrics'] = text
    _m._suno_awaiting_input.pop((d['chat_id'], d['user_id']), None)
    await callback.answer("Текст сохранён." if text else "Текст удалён.")
    render, keyboard = _m._render_settings('suno', request_id)
    await _m._edit_or_send(callback.message.bot, d, request_id, render, keyboard)


@music_suno_extras_router.callback_query(F.data.startswith("sunolyrclear:"))
async def music_lyrics_clear_callback(callback: types.CallbackQuery):
    import handlers.music as _m

    request_id, d, wait = _suno_lyrics_guard(callback)
    if not d:
        await callback.answer("Запрос устарел. Открой /music заново.", show_alert=True)
        return
    wait['buffer'] = ''
    await callback.answer("Буфер очищен")
    await _m._edit_or_send(
        callback.message.bot, d, request_id,
        _lyrics_collect_text(''), _lyrics_collect_keyboard(request_id, False),
    )


@music_suno_extras_router.callback_query(F.data.startswith("sunolyrback:"))
async def music_lyrics_back_callback(callback: types.CallbackQuery):
    import handlers.music as _m

    request_id, d, wait = _suno_lyrics_guard(callback)
    if not d:
        await callback.answer("Запрос устарел. Открой /music заново.", show_alert=True)
        return
    _m._suno_awaiting_input.pop((d['chat_id'], d['user_id']), None)
    await callback.answer()
    render, keyboard = _m._render_settings('suno', request_id)
    await _m._edit_or_send(callback.message.bot, d, request_id, render, keyboard)
