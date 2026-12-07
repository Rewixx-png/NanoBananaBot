"""Suno Custom Singing Voice endpoints (6-endpoint validate/generate/check flow).

Extracted from ``services/suno_extra.py`` for modularity. Lookups for
``_call_with_keys`` and ``_poll_voice_validate`` go through ``services.suno_extra``
so existing unit-test monkeypatches remain transparent.
"""

from typing import Any, Optional, Tuple

import aiohttp

from config import SUNO_POLL_INTERVAL, SUNO_POLL_TIMEOUT
from utils import http_session


async def voice_validate_info(task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/voice/validate-info."""
    import services.suno_extra as _extra

    body, _, err = await _extra._call_with_keys(
        'GET', '/voice/validate-info', params={'taskId': task_id.strip()}
    )
    if err or not body:
        return None, err or 'Не удалось получить проверочную фразу.'
    return body.get('data') or {}, None


async def _poll_voice_validate(
    session: aiohttp.ClientSession,
    task_id: str,
    key: str,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[dict], Optional[str]]:
    import services.suno_extra as _extra

    waited = 0
    while waited <= 180:
        if _extra._is_cancelled(cancel_event):
            return None, 'Отменено.'
        _, poll = await _extra._get(session, '/voice/validate-info', key, {'taskId': task_id})
        data = poll.get('data') or {}
        st = str(data.get('status') or '')
        if st in ('wait_validating', 'success') and data.get('validateInfo'):
            return data, None
        if st in ('processing_validate_fail', 'fail'):
            return None, f"Ошибка валидации: {data.get('errorMessage') or st}"
        if status_cb:
            try:
                await status_cb(f'Готовлю проверочную фразу… ({waited}с)')
            except Exception:
                pass
        if await _extra._wait_or_cancel(cancel_event, 3):
            return None, 'Отменено.'
        waited += 3
    return None, 'Таймаут подготовки проверочной фразы.'


async def voice_validate(
    voice_url: str,
    vocal_start_s: int,
    vocal_end_s: int,
    *,
    language: str = 'ru',
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/voice/validate + poll GET /api/v1/voice/validate-info."""
    import services.suno_extra as _extra

    if int(vocal_end_s) <= int(vocal_start_s):
        return None, 'Конец фрагмента должен быть больше начала.'
    payload = {
        'voiceUrl': voice_url.strip(),
        'vocalStartS': max(0, int(vocal_start_s)),
        'vocalEndS': int(vocal_end_s),
        'language': language,
        'callBackUrl': _extra._PLACEHOLDER_CALLBACK,
    }
    body, key, err = await _extra._call_with_keys('POST', '/voice/validate', payload=payload)
    if err or not body or not key:
        return None, err or 'Не удалось начать создание голоса.'
    task_id = (body.get('data') or {}).get('taskId')
    if not task_id:
        return None, 'Suno не вернул taskId валидации.'
    async with http_session() as session:
        return await _extra._poll_voice_validate(session, task_id, key, status_cb, cancel_event)


async def voice_regenerate(
    task_id: str,
    *,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/voice/regenerate (uses calBackUrl per API schema) + poll validate-info."""
    import services.suno_extra as _extra

    payload = {
        'taskId': task_id.strip(),
        'calBackUrl': _extra._PLACEHOLDER_CALLBACK,
    }
    body, key, err = await _extra._call_with_keys('POST', '/voice/regenerate', payload=payload)
    if err or not body or not key:
        return None, err or 'Не удалось обновить фразу.'
    new_tid = (body.get('data') or {}).get('taskId') or task_id.strip()
    async with http_session() as session:
        return await _extra._poll_voice_validate(session, new_tid, key, status_cb, cancel_event)


async def voice_record_info(task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/voice/record-info."""
    import services.suno_extra as _extra

    body, _, err = await _extra._call_with_keys(
        'GET', '/voice/record-info', params={'taskId': task_id.strip()}
    )
    if err or not body:
        return None, err or 'Не удалось получить данные голоса.'
    return body.get('data') or {}, None


async def voice_generate(
    task_id: str,
    verify_url: str,
    *,
    voice_name: str = '',
    description: str = '',
    style: str = '',
    singer_skill_level: str = 'beginner',
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/voice/generate + poll GET /api/v1/voice/record-info."""
    import services.suno_extra as _extra

    payload: dict[str, Any] = {
        'taskId': task_id.strip(),
        'verifyUrl': verify_url.strip(),
        'singerSkillLevel': singer_skill_level,
        'callBackUrl': _extra._PLACEHOLDER_CALLBACK,
    }
    if voice_name:
        payload['voiceName'] = voice_name[:80]
    if description:
        payload['description'] = description[:300]
    if style:
        payload['style'] = style[:200]

    body, key, err = await _extra._call_with_keys('POST', '/voice/generate', payload=payload)
    if err or not body or not key:
        return None, err or 'Не удалось запустить создание голоса.'
    gen_tid = (body.get('data') or {}).get('taskId') or task_id.strip()

    waited = 0
    async with http_session() as session:
        while waited <= SUNO_POLL_TIMEOUT:
            if _extra._is_cancelled(cancel_event):
                return None, 'Отменено.'
            _, poll = await _extra._get(session, '/voice/record-info', key, {'taskId': gen_tid})
            data = poll.get('data') or {}
            st = str(data.get('status') or '')
            if st == 'success' and data.get('voiceId'):
                return data, None
            if st in ('processing_validate_fail', 'fail'):
                return None, f"Ошибка создания голоса: {data.get('errorMessage') or st}"
            if status_cb:
                try:
                    await status_cb(f'Обучаю голос… ({waited}с)')
                except Exception:
                    pass
            if await _extra._wait_or_cancel(cancel_event, SUNO_POLL_INTERVAL):
                return None, 'Отменено.'
            waited += SUNO_POLL_INTERVAL
    return None, 'Таймаут создания голоса.'


async def voice_check_availability(task_id: str) -> Tuple[Optional[bool], Optional[str]]:
    """POST /api/v1/voice/check-voice (snake_case task_id per API schema)."""
    import services.suno_extra as _extra

    body, _, err = await _extra._call_with_keys(
        'POST', '/voice/check-voice', payload={'task_id': task_id.strip()}
    )
    if err or not body:
        return None, err or 'Не удалось проверить доступность голоса.'
    return bool((body.get('data') or {}).get('isAvailable')), None
