"""Suno Studio handlers for Custom Singing Voices, Personas, and Reference uploads.

Extracted from ``handlers/music_studio_tracks.py`` for modularity.
"""

import re
from html import escape

from aiogram import F, types
from aiogram.types import InlineKeyboardMarkup

from database.suno import (
    delete_suno_persona,
    delete_suno_voice,
    get_suno_personas,
    get_suno_voice_by_id,
    get_suno_voices,
    save_suno_voice,
)
from handlers.music_studio import (
    _edit_or_send,
    _extract_and_upload_media,
    _new_sid,
    _progress_html,
    _run_with_progress,
    _studio_awaiting,
    _studio_sessions,
    music_studio_router,
)
from handlers.music_studio_ui import (
    persona_detail_keyboard,
    persona_detail_text,
    studio_hub_keyboard,
    suno_refs_keyboard,
    suno_refs_text,
    voice_detail_keyboard,
    voice_detail_text,
    voices_hub_keyboard,
    voices_hub_text,
)
from handlers.music_ui import _cut, tg_icon, ui_button
from services.suno_service import (
    SUNO_SINGER_SKILLS,
    SUNO_VOICE_LANGUAGES,
    voice_check_availability,
    voice_generate,
    voice_regenerate,
    voice_validate,
)
from state import pending_suno_configs


@music_studio_router.callback_query(F.data == "ss:voices")
async def ss_voices_hub(callback: types.CallbackQuery):
    _studio_awaiting.pop((callback.message.chat.id, callback.from_user.id), None)
    await callback.answer()
    personas = await get_suno_personas(callback.from_user.id)
    voices = await get_suno_voices(callback.from_user.id)
    await _edit_or_send(
        callback.bot, callback.message.chat.id, callback.message.message_id,
        voices_hub_text(personas, voices), voices_hub_keyboard(personas, voices),
    )


@music_studio_router.callback_query(F.data == "ssv:new")
async def ssv_new_start(callback: types.CallbackQuery):
    await callback.answer()
    sid = _new_sid()
    chat_id = callback.message.chat.id
    thread_id = callback.message.message_thread_id if callback.message.chat.is_forum else None
    _studio_sessions[sid] = {
        'kind': 'voice_clone', 'user_id': callback.from_user.id,
        'chat_id': chat_id, 'msg_id': callback.message.message_id, 'thread_id': thread_id,
        'language': 'ru', 'skill': 'beginner', 'start_s': 0, 'end_s': 20,
        'voice_url': '', 'task_id': '', 'validate_info': '',
    }
    rows = [
        [ui_button(lbl, callback_data=f"ssv:lang:{sid}:{code}") for code, lbl in SUNO_VOICE_LANGUAGES[i:i + 2]]
        for i in range(0, len(SUNO_VOICE_LANGUAGES), 2)
    ]
    rows.append([ui_button("← Назад", callback_data="ss:voices")])
    await _edit_or_send(
        callback.bot, chat_id, callback.message.message_id,
        f"{tg_icon('microphone', '🎙')} <b>Новый голос Suno</b> · <i>шаг 1/3</i>\n\n"
        "Выбери язык проверочной фразы:",
        InlineKeyboardMarkup(inline_keyboard=rows), thread_id,
    )


async def _show_voice_phrase_step(bot, sid: str, sess: dict, msg_id: int) -> None:
    _studio_awaiting[(sess['chat_id'], sess['user_id'])] = {
        'mode': 'voice_verify', 'sid': sid, 'msg_id': msg_id, 'thread_id': sess.get('thread_id'),
    }
    skill = sess.get('skill', 'beginner')
    next_idx = ([k for k, _ in SUNO_SINGER_SKILLS].index(skill) + 1) % len(SUNO_SINGER_SKILLS)
    next_skill, _ = SUNO_SINGER_SKILLS[next_idx]
    cur_skill_lbl = dict(SUNO_SINGER_SKILLS).get(skill, skill)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            ui_button("Другая фраза", callback_data=f"ssv:regen:{sid}", icon="sparkle"),
            ui_button(f"Уровень: {cur_skill_lbl}", callback_data=f"ssv:skill:{sid}:{next_skill}"),
        ],
        [ui_button("← Голоса", callback_data="ss:voices")],
    ])
    text = (
        f"{tg_icon('microphone', '🎙')} <b>Проверочная фраза</b> · <i>шаг 3/3</i>\n\n"
        f"<blockquote>{escape(sess.get('validate_info') or '—')}</blockquote>\n\n"
        "Пропой (или запиши) эту фразу и пришли голосовым/аудио.\n"
        "<i>В подписи можно указать имя голоса, например:</i> <code>Мой рок-вокал</code>"
    )
    await _edit_or_send(bot, sess['chat_id'], msg_id, text, kb, sess.get('thread_id'))


async def _ssv_lang(callback: types.CallbackQuery, parts: list[str], chat_id: int, msg_id: int, uid: int, thread_id) -> None:
    sid, lang = parts[2], parts[3]
    sess = _studio_sessions.get(sid)
    if not sess or sess['user_id'] != uid:
        await callback.answer("Сессия устарела.", show_alert=True)
        return
    sess['language'] = lang
    await callback.answer()
    _studio_awaiting[(chat_id, uid)] = {
        'mode': 'voice_src', 'sid': sid, 'msg_id': msg_id, 'thread_id': thread_id,
    }
    kb = InlineKeyboardMarkup(inline_keyboard=[[ui_button("← Назад", callback_data="ss:voices")]])
    await _edit_or_send(
        callback.bot, chat_id, msg_id,
        f"{tg_icon('microphone', '🎙')} <b>Новый голос Suno</b> · <i>шаг 2/3</i>\n\n"
        "Пришли исходное аудио/голосовое с вокалом (или URL).\n"
        "В подписи можно указать отрезок в секундах, например <code>0-25</code> (по умолчанию <code>0-20</code>).",
        kb, thread_id,
    )


async def _ssv_regen(callback: types.CallbackQuery, parts: list[str], chat_id: int, msg_id: int, uid: int, thread_id) -> None:
    sid = parts[2]
    sess = _studio_sessions.get(sid)
    if not sess or sess['user_id'] != uid or not sess.get('task_id'):
        await callback.answer("Сессия устарела.", show_alert=True)
        return
    await callback.answer()
    data, _, _, mid = await _run_with_progress(
        callback.bot, chat_id, msg_id, uid, 'Новая фраза',
        lambda cb, ev: voice_regenerate(sess['task_id'], status_cb=cb, cancel_event=ev), thread_id,
    )
    if not data:
        return
    sess['task_id'] = data.get('taskId') or sess['task_id']
    sess['validate_info'] = data.get('validateInfo') or ''
    await _show_voice_phrase_step(callback.bot, sid, sess, mid)


async def _ssv_skill(callback: types.CallbackQuery, parts: list[str], chat_id: int, msg_id: int, uid: int, thread_id) -> None:
    sid, skill = parts[2], parts[3]
    sess = _studio_sessions.get(sid)
    if not sess or sess['user_id'] != uid:
        await callback.answer("Сессия устарела.", show_alert=True)
        return
    sess['skill'] = skill
    await callback.answer()
    await _show_voice_phrase_step(callback.bot, sid, sess, msg_id)


async def _ssv_view(callback: types.CallbackQuery, parts: list[str], chat_id: int, msg_id: int, uid: int, thread_id) -> None:
    v = await get_suno_voice_by_id(int(parts[2]), uid)
    if not v:
        await callback.answer("Голос не найден.", show_alert=True)
        return
    await callback.answer()
    await _edit_or_send(callback.bot, chat_id, msg_id, voice_detail_text(v), voice_detail_keyboard(v), thread_id)


async def _ssv_check(callback: types.CallbackQuery, parts: list[str], chat_id: int, msg_id: int, uid: int, thread_id) -> None:
    v = await get_suno_voice_by_id(int(parts[2]), uid)
    if not v:
        await callback.answer("Голос не найден.", show_alert=True)
        return
    avail, err = await voice_check_availability(v['task_id'])
    if err is not None:
        await callback.answer(_cut(err, 180), show_alert=True)
        return
    await callback.answer("Доступен!" if avail else "Пока недоступен")
    await _edit_or_send(callback.bot, chat_id, msg_id, voice_detail_text(v, avail=avail), voice_detail_keyboard(v), thread_id)


async def _ssv_del(callback: types.CallbackQuery, parts: list[str], chat_id: int, msg_id: int, uid: int, thread_id) -> None:
    await delete_suno_voice(int(parts[2]), uid)
    await callback.answer("Голос удалён")
    personas = await get_suno_personas(uid)
    voices = await get_suno_voices(uid)
    await _edit_or_send(callback.bot, chat_id, msg_id, voices_hub_text(personas, voices), voices_hub_keyboard(personas, voices), thread_id)


async def _ssv_pview(callback: types.CallbackQuery, parts: list[str], chat_id: int, msg_id: int, uid: int, thread_id) -> None:
    pid = int(parts[2])
    personas = await get_suno_personas(uid)
    p = next((x for x in personas if x['id'] == pid), None)
    if not p:
        await callback.answer("Персона не найдена.", show_alert=True)
        return
    await callback.answer()
    await _edit_or_send(callback.bot, chat_id, msg_id, persona_detail_text(p), persona_detail_keyboard(p), thread_id)


async def _ssv_pdel(callback: types.CallbackQuery, parts: list[str], chat_id: int, msg_id: int, uid: int, thread_id) -> None:
    await delete_suno_persona(int(parts[2]), uid)
    await callback.answer("Персона удалена")
    personas = await get_suno_personas(uid)
    voices = await get_suno_voices(uid)
    await _edit_or_send(callback.bot, chat_id, msg_id, voices_hub_text(personas, voices), voices_hub_keyboard(personas, voices), thread_id)


_SSV_DISPATCH = {
    'lang': _ssv_lang,
    'regen': _ssv_regen,
    'skill': _ssv_skill,
    'view': _ssv_view,
    'check': _ssv_check,
    'del': _ssv_del,
    'pview': _ssv_pview,
    'pdel': _ssv_pdel,
}


@music_studio_router.callback_query(F.data.startswith("ssv:"))
async def ssv_cb(callback: types.CallbackQuery):
    parts = callback.data.split(':')
    handler = _SSV_DISPATCH.get(parts[1])
    if not handler:
        await callback.answer()
        return
    chat_id = callback.message.chat.id
    msg_id = callback.message.message_id
    uid = callback.from_user.id
    thread_id = callback.message.message_thread_id if callback.message.chat.is_forum else None
    await handler(callback, parts, chat_id, msg_id, uid, thread_id)


# ── Voice & Reference upload input handlers ──────────────────────────────

async def handle_voice_src_input(message: types.Message, wait: dict, text: str) -> None:
    chat_id, uid = message.chat.id, message.from_user.id
    msg_id, thread_id = wait.get('msg_id'), wait.get('thread_id')
    sid = wait['sid']
    sess = _studio_sessions.get(sid)
    if not sess:
        return
    await _edit_or_send(message.bot, chat_id, msg_id, _progress_html('Загрузка вокала', 'Загружаю аудио…'), None, thread_id)
    url, _, err = await _extract_and_upload_media(message, accept=('audio', 'voice', 'document', 'url'))
    if err or not url:
        _studio_awaiting[(chat_id, uid)] = wait
        await _edit_or_send(
            message.bot, chat_id, msg_id,
            f"<b>Ошибка:</b> {escape(err or 'не удалось загрузить')}\nПришли аудио/голосовое или URL.",
            InlineKeyboardMarkup(inline_keyboard=[[ui_button("← Голоса", callback_data="ss:voices")]]),
            thread_id,
        )
        return
    nums = re.findall(r'\d+', text)
    start_s = int(nums[0]) if len(nums) >= 2 else 0
    end_s = int(nums[1]) if len(nums) >= 2 and int(nums[1]) > start_s else max(start_s + 20, 20)
    sess['voice_url'] = url
    sess['start_s'], sess['end_s'] = start_s, end_s
    data, _, _, mid = await _run_with_progress(
        message.bot, chat_id, msg_id, uid, 'Подготовка голоса',
        lambda cb, ev: voice_validate(url, start_s, end_s, language=sess['language'], status_cb=cb, cancel_event=ev),
        thread_id,
    )
    if not data:
        return
    sess['task_id'] = data.get('taskId') or ''
    sess['validate_info'] = data.get('validateInfo') or ''
    await _show_voice_phrase_step(message.bot, sid, sess, mid)


async def handle_voice_verify_input(message: types.Message, wait: dict, text: str) -> None:
    chat_id, uid = message.chat.id, message.from_user.id
    msg_id, thread_id = wait.get('msg_id'), wait.get('thread_id')
    sid = wait['sid']
    sess = _studio_sessions.get(sid)
    if not sess:
        return
    await _edit_or_send(message.bot, chat_id, msg_id, _progress_html('Загрузка записи', 'Отправляю верификацию…'), None, thread_id)
    url, _, err = await _extract_and_upload_media(message, accept=('audio', 'voice', 'document', 'url'))
    if err or not url:
        _studio_awaiting[(chat_id, uid)] = wait
        await _edit_or_send(
            message.bot, chat_id, msg_id,
            f"<b>Ошибка:</b> {escape(err or 'пришли голосовое/аудио')}",
            InlineKeyboardMarkup(inline_keyboard=[[ui_button("← Голоса", callback_data="ss:voices")]]),
            thread_id,
        )
        return
    voice_name = text[:80] if text and not text.startswith('http') else f"Голос {sid[:4]}"
    data, _, _, mid = await _run_with_progress(
        message.bot, chat_id, msg_id, uid, 'Обучение голоса Suno',
        lambda cb, ev: voice_generate(
            sess['task_id'], url, voice_name=voice_name,
            singer_skill_level=sess.get('skill', 'beginner'),
            status_cb=cb, cancel_event=ev,
        ),
        thread_id,
    )
    if not data or not data.get('voiceId'):
        return
    vid = await save_suno_voice(
        uid, data.get('taskId') or sess['task_id'], data['voiceId'],
        voice_name, skill_level=sess.get('skill', 'beginner'), language=sess.get('language', 'ru'),
    )
    v_obj = await get_suno_voice_by_id(vid, uid) if vid else None
    if v_obj:
        await _edit_or_send(message.bot, chat_id, mid, voice_detail_text(v_obj), voice_detail_keyboard(v_obj), thread_id)
    else:
        await _edit_or_send(message.bot, chat_id, mid, f"Голос создан: <code>{escape(data['voiceId'])}</code>", studio_hub_keyboard(), thread_id)


async def handle_suno_ref_upload_input(message: types.Message, wait: dict, text: str) -> None:
    chat_id, uid = message.chat.id, message.from_user.id
    msg_id, thread_id = wait.get('msg_id'), wait.get('thread_id')
    req_id = wait['request_id']
    ref_kind = wait['ref_kind']
    d = pending_suno_configs.get(req_id)
    if not d:
        return
    accept_map = {
        'image': ('photo', 'document', 'url'),
        'video': ('video', 'document', 'url'),
        'audio': ('audio', 'voice', 'document', 'url'),
        'midi': ('document', 'url'),
    }
    await _edit_or_send(message.bot, chat_id, msg_id, _progress_html('Загрузка референса', 'Отправляю файл…'), None, thread_id)
    url, _, err = await _extract_and_upload_media(message, accept=accept_map.get(ref_kind, ('document', 'url')))
    if err or not url:
        _studio_awaiting[(chat_id, uid)] = wait
        await _edit_or_send(
            message.bot, chat_id, msg_id,
            f"<b>Ошибка:</b> {escape(err or 'не удалось загрузить')}\nПопробуй ещё раз.",
            InlineKeyboardMarkup(inline_keyboard=[[ui_button("← Референсы", callback_data=f"sunorefs:{req_id}")]]),
            thread_id,
        )
        return
    cfg = d['cfg']
    cfg['custom_mode'] = '0'
    key_map = {'image': ('image_urls', 5), 'video': ('video_urls', 1), 'audio': ('audio_urls', 5), 'midi': ('midi_urls', 1)}
    cfg_key, limit = key_map[ref_kind]
    arr = list(cfg.get(cfg_key) or [])
    if len(arr) >= limit:
        arr.pop(0)
    arr.append(url)
    cfg[cfg_key] = arr
    await _edit_or_send(message.bot, chat_id, msg_id, suno_refs_text(req_id, d), suno_refs_keyboard(req_id, d), thread_id)
