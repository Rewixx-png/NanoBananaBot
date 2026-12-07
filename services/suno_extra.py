"""Extended Suno API endpoints: lyrics, style boost, covers, recovery,
WAV, stem separation, MIDI (+ SMF encoder), MP4 video, and Suno Voice.
"""

import logging
from utils import http_session
import struct
from typing import Any, Optional, Tuple

import aiohttp

from services.suno_service import (
    SUNO_POLL_INTERVAL,
    SUNO_POLL_TIMEOUT,
    _PLACEHOLDER_CALLBACK,
    _call_with_keys,
    _download_bytes,
    _get,
    _is_cancelled,
    _wait_or_cancel,
)

logger = logging.getLogger(__name__)

SUNO_STEM_NAMES: tuple[str, ...] = (
    'Lead Vocal', 'Drum Kit', 'Kick', 'Snare', 'Risers', 'Bass', 'Backing Vocals',
    'Piano', 'Electric Guitar', 'Percussion', 'String Section', 'Synth',
    'Acoustic Guitar', 'Sound Effects', 'Synth Pad', 'Synth Bass', 'Guitar',
    'Brass Section', 'Organ', 'Electronic Drum Kit', 'Lead Electric Guitar',
    'Synth Keys', 'Rhythm Electric Guitar', 'Electric Piano', 'Upright Bass',
    'Keyboards', 'Distorted Electric Guitar', 'Synth Strings', 'Synth Lead',
    'Woodwinds', 'Rhythm Acoustic Guitar', 'Flute', 'Harp', 'Tambourine',
    'Trumpet', 'Arpeggiator', 'Accordion', 'Fiddle', 'Pedal Steel Guitar',
    'Synth Voice', 'Violin', 'Digital Piano', 'Synth Brass', 'Mandolin', 'Choir',
    'Banjo', 'Bells', 'Clarinet', 'Tenor Saxophone', 'Trombone', 'Shaker',
    'French Horn', 'Glockenspiel', 'Electric Bass', 'Cello', 'Timpani',
    'Harmonica', 'Marimba', 'Vibraphone', 'Lap Steel Guitar', 'Saxophone',
    'Orchestra', 'Horns', 'Cymbals', 'Hand Clap', 'Oboe', 'Celesta', 'Congas',
    'Drone', 'Alto Saxophone', 'Double Bass', 'Ukulele', 'Harpsichord',
    'Baritone Saxophone', 'Xylophone', 'Tuba', 'Bass Guitar', 'Whistle',
    'Lead Guitar', 'Rhodes', '808', 'Bongos', 'Bassoon', 'Cowbell', 'Viola',
    'Sitar', 'Steel Drums', 'Piccolo', 'Theremin', 'Bagpipes', 'Hi-Hat',
    'Music Box', 'Melodica', 'Tabla', 'Koto', 'Djembe', 'Taiko', 'Didgeridoo',
)

SUNO_VOICE_LANGUAGES: tuple[tuple[str, str], ...] = (
    ('ru', 'Русский'),
    ('en', 'English'),
    ('zh', '中文'),
    ('es', 'Español'),
    ('fr', 'Français'),
    ('de', 'Deutsch'),
    ('pt', 'Português'),
    ('ja', '日本語'),
    ('ko', '한국어'),
    ('hi', 'हिन्दी'),
)

SUNO_SINGER_SKILLS: tuple[tuple[str, str], ...] = (
    ('beginner', 'Начальный'),
    ('intermediate', 'Средний'),
    ('advanced', 'Продвинутый'),
    ('professional', 'Профи'),
)

_STEM_URL_FIELDS: tuple[tuple[str, str], ...] = (
    ('vocalUrl', 'Vocals'),
    ('instrumentalUrl', 'Instrumental'),
    ('backingVocalsUrl', 'Backing Vocals'),
    ('drumsUrl', 'Drums'),
    ('bassUrl', 'Bass'),
    ('guitarUrl', 'Guitar'),
    ('keyboardUrl', 'Keyboard'),
    ('percussionUrl', 'Percussion'),
    ('stringsUrl', 'Strings'),
    ('synthUrl', 'Synth'),
    ('fxUrl', 'FX'),
    ('brassUrl', 'Brass'),
    ('woodwindsUrl', 'Woodwinds'),
)


# ── Lyrics & Timestamped Lyrics ──────────────────────────────────────────

async def get_lyrics_record_info(task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/lyrics/record-info."""
    body, _, err = await _call_with_keys('GET', '/lyrics/record-info', params={'taskId': task_id.strip()})
    if err or not body:
        return None, err or 'Не удалось получить статус текста.'
    return body.get('data') or {}, None


async def generate_lyrics(
    prompt: str,
    *,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/lyrics + poll GET /api/v1/lyrics/record-info."""
    if _is_cancelled(cancel_event):
        return None, 'Отменено.'
    payload = {
        'prompt': (prompt or '').strip()[:1200],
        'callBackUrl': _PLACEHOLDER_CALLBACK,
    }
    body, key, err = await _call_with_keys('POST', '/lyrics', payload=payload)
    if err or not body or not key:
        return None, err or 'Suno не ответил.'
    task_id = (body.get('data') or {}).get('taskId')
    if not task_id:
        return None, 'Suno не вернул taskId для текста.'

    waited = 0
    async with http_session() as session:
        while waited <= 180:
            if _is_cancelled(cancel_event):
                return None, 'Генерация текста отменена.'
            _, poll = await _get(session, '/lyrics/record-info', key, {'taskId': task_id})
            data = poll.get('data') or {}
            status = str(data.get('status') or '')
            if status == 'SUCCESS':
                items = (data.get('response') or {}).get('data') or []
                out = [
                    {
                        'title': str(i.get('title') or f'Вариант {idx}'),
                        'text': str(i.get('text') or '').strip(),
                        'status': str(i.get('status') or 'complete'),
                    }
                    for idx, i in enumerate(items, 1)
                    if (i.get('text') or '').strip()
                ]
                if out:
                    return out, None
                return None, 'Suno вернул пустой текст.'
            if status.endswith('_FAILED') or status in ('SENSITIVE_WORD_ERROR', 'CALLBACK_EXCEPTION'):
                reason = data.get('errorMessage') or status
                return None, f'Ошибка генерации текста: {reason}'
            if status_cb:
                try:
                    await status_cb(f'Пишу текст… ({waited}с)')
                except Exception:
                    pass
            if await _wait_or_cancel(cancel_event, 3):
                return None, 'Генерация текста отменена.'
            waited += 3
    return None, 'Таймаут генерации текста.'


async def get_timestamped_lyrics(task_id: str, audio_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/generate/get-timestamped-lyrics."""
    payload = {'taskId': task_id.strip(), 'audioId': audio_id.strip()}
    body, _, err = await _call_with_keys('POST', '/generate/get-timestamped-lyrics', payload=payload)
    if err or not body:
        return None, err or 'Не удалось получить таймкоды.'
    return body.get('data') or {}, None


def format_lrc(aligned_words: list[dict]) -> str:
    """Convert Suno alignedWords into standard .lrc lines."""
    if not aligned_words:
        return ''
    lines: list[str] = []
    cur_line: list[str] = []
    line_start: Optional[float] = None

    def _ts(sec: float) -> str:
        s = max(0.0, float(sec))
        m = int(s // 60)
        rem = s - m * 60
        return f'[{m:02d}:{rem:05.2f}]'

    for w in aligned_words:
        word = str(w.get('word') or '')
        start = w.get('startS')
        if start is None:
            start = w.get('start_s')
        if start is None:
            start = w.get('start', 0.0)
        if not word:
            continue
        parts = word.split('\n')
        for idx, part in enumerate(parts):
            if idx > 0 and cur_line:
                lines.append(f'{_ts(line_start or 0.0)} {"".join(cur_line).strip()}')
                cur_line = []
                line_start = None
            if part:
                if line_start is None:
                    try:
                        line_start = float(start)
                    except (TypeError, ValueError):
                        line_start = 0.0
                cur_line.append(part)
    if cur_line:
        lines.append(f'{_ts(line_start or 0.0)} {"".join(cur_line).strip()}')
    return '\n'.join(line for line in lines if line.strip())


# ── Style Boost ──────────────────────────────────────────────────────────

async def boost_music_style(content: str) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/style/generate — expand concise tags into rich style prompt."""
    clean = (content or '').strip()
    if not clean:
        return None, 'Укажи базовое описание стиля.'
    body, _, err = await _call_with_keys('POST', '/style/generate', payload={'content': clean[:1000]})
    if err or not body:
        return None, err or 'Не удалось усилить стиль.'
    data = body.get('data') or {}
    if data.get('successFlag') == 2:
        return None, f"Ошибка усиления стиля: {data.get('errorMessage') or 'failed'}"
    return data, None


# ── Music Cover Art ──────────────────────────────────────────────────────

async def get_music_cover_details(task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/suno/cover/record-info."""
    body, _, err = await _call_with_keys('GET', '/suno/cover/record-info', params={'taskId': task_id.strip()})
    if err or not body:
        return None, err or 'Не удалось получить статус обложки.'
    return body.get('data') or {}, None


async def generate_music_cover(
    task_id: str,
    *,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[bytes]], Optional[str]]:
    """POST /api/v1/suno/cover/generate + poll GET /api/v1/suno/cover/record-info."""
    if _is_cancelled(cancel_event):
        return None, 'Отменено.'
    payload = {'taskId': task_id.strip(), 'callBackUrl': _PLACEHOLDER_CALLBACK}
    body, key, err = await _call_with_keys('POST', '/suno/cover/generate', payload=payload, accept_codes=(200, 409))
    if err or not body or not key:
        return None, err or 'Не удалось запустить генерацию обложки.'
    cover_task_id = (body.get('data') or {}).get('taskId') or task_id.strip()

    waited = 0
    async with http_session() as session:
        while waited <= 180:
            if _is_cancelled(cancel_event):
                return None, 'Генерация обложки отменена.'
            _, poll = await _get(session, '/suno/cover/record-info', key, {'taskId': cover_task_id})
            data = poll.get('data') or {}
            flag = data.get('successFlag')
            resp_obj = data.get('response') or {}
            images = resp_obj.get('images') or data.get('images') or []
            if images or flag in (1, 'SUCCESS', 'COMPLETE'):
                urls = [u for u in images if isinstance(u, str) and u.startswith('http')]
                if not urls and isinstance(resp_obj, dict):
                    for k in ('imageUrl', 'image_url', 'coverUrl'):
                        if resp_obj.get(k):
                            urls.append(resp_obj[k])
                imgs: list[bytes] = []
                for u in urls[:4]:
                    raw = await _download_bytes(session, u, timeout=60)
                    if raw:
                        imgs.append(raw)
                if imgs:
                    return imgs, None
                if flag in (1, 'SUCCESS', 'COMPLETE'):
                    return None, 'Обложки готовы, но не удалось скачать изображения.'
            if flag in (2, 3, 'CREATE_TASK_FAILED', 'GENERATE_FAILED') or data.get('errorMessage'):
                return None, f"Ошибка генерации обложки: {data.get('errorMessage') or flag}"
            if status_cb:
                try:
                    await status_cb(f'Рисую обложки… ({waited}с)')
                except Exception:
                    pass
            if await _wait_or_cancel(cancel_event, 4):
                return None, 'Генерация обложки отменена.'
            waited += 4
    return None, 'Таймаут генерации обложки.'


# ── Audio Recovery ───────────────────────────────────────────────────────

async def get_recovery_audio_details(recovery_task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/suno/recovery/record-info?task_id=..."""
    body, _, err = await _call_with_keys(
        'GET', '/suno/recovery/record-info',
        params={'task_id': recovery_task_id.strip()},
        accept_codes=(200, 201),
    )
    if err or not body:
        return None, err or 'Не удалось проверить статус восстановления.'
    return body, None


async def recover_audio(
    suno_task_id: str,
    *,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/suno/recovery + poll GET /api/v1/suno/recovery/record-info."""
    if _is_cancelled(cancel_event):
        return None, 'Отменено.'
    payload = {'sunoTaskId': suno_task_id.strip(), 'callBackUrl': _PLACEHOLDER_CALLBACK}
    body, key, err = await _call_with_keys('POST', '/suno/recovery', payload=payload)
    if err or not body or not key:
        return None, err or 'Не удалось создать задачу восстановления.'
    rec_id = (body.get('data') or {}).get('task_id') or (body.get('data') or {}).get('taskId')
    if not rec_id:
        return None, 'Suno не вернул task_id восстановления.'

    waited = 0
    async with http_session() as session:
        while waited <= 180:
            if _is_cancelled(cancel_event):
                return None, 'Восстановление отменено.'
            _, poll = await _get(session, '/suno/recovery/record-info', key, {'task_id': rec_id})
            code = poll.get('code')
            if code == 200:
                tracks = poll.get('data') or []
                recovered = []
                for item in tracks:
                    url = item.get('audio_url') or ''
                    raw = await _download_bytes(session, url, timeout=120) if url else None
                    recovered.append({
                        'id': item.get('id') or '',
                        'status': item.get('status') or ('success' if raw else 'failed'),
                        'audio_url': url,
                        'audio': raw,
                        'error': item.get('error') or '',
                    })
                return recovered, None
            if code != 201:
                return None, f"Ошибка восстановления: {poll.get('msg') or f'код {code}'}"
            if status_cb:
                try:
                    await status_cb(f'Восстанавливаю ссылки… ({waited}с)')
                except Exception:
                    pass
            if await _wait_or_cancel(cancel_event, 4):
                return None, 'Восстановление отменено.'
            waited += 4
    return None, 'Таймаут восстановления ссылок.'


# ── WAV Conversion ───────────────────────────────────────────────────────

async def get_wav_conversion_details(task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/wav/record-info."""
    body, _, err = await _call_with_keys('GET', '/wav/record-info', params={'taskId': task_id.strip()})
    if err or not body:
        return None, err or 'Не удалось получить статус WAV.'
    return body.get('data') or {}, None


async def convert_to_wav(
    task_id: str,
    audio_id: str,
    *,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/wav/generate + poll GET /api/v1/wav/record-info."""
    if _is_cancelled(cancel_event):
        return None, 'Отменено.'
    payload = {
        'taskId': task_id.strip(),
        'audioId': audio_id.strip(),
        'callBackUrl': _PLACEHOLDER_CALLBACK,
    }
    body, key, err = await _call_with_keys('POST', '/wav/generate', payload=payload)
    if err or not body or not key:
        return None, err or 'Не удалось запустить конвертацию WAV.'
    wav_task_id = (body.get('data') or {}).get('taskId')
    if not wav_task_id:
        return None, 'Suno не вернул taskId для WAV.'

    waited = 0
    async with http_session() as session:
        while waited <= 300:
            if _is_cancelled(cancel_event):
                return None, 'Конвертация WAV отменена.'
            _, poll = await _get(session, '/wav/record-info', key, {'taskId': wav_task_id})
            data = poll.get('data') or {}
            flag = str(data.get('successFlag') or '')
            wav_url = (data.get('response') or {}).get('audioWavUrl') or ''
            if flag == 'SUCCESS' and wav_url:
                raw = await _download_bytes(session, wav_url, timeout=180)
                return {'task_id': wav_task_id, 'url': wav_url, 'audio': raw}, None
            if flag.endswith('_FAILED') or flag == 'CALLBACK_EXCEPTION':
                return None, f"Ошибка WAV: {data.get('errorMessage') or flag}"
            if status_cb:
                try:
                    await status_cb(f'Конвертирую в WAV… ({waited}с)')
                except Exception:
                    pass
            if await _wait_or_cancel(cancel_event, 4):
                return None, 'Конвертация WAV отменена.'
            waited += 4
    return None, 'Таймаут конвертации WAV.'


# ── Vocal & Instrument Stem Separation ───────────────────────────────────

async def get_vocal_separation_details(task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/vocal-removal/record-info."""
    body, _, err = await _call_with_keys('GET', '/vocal-removal/record-info', params={'taskId': task_id.strip()})
    if err or not body:
        return None, err or 'Не удалось получить статус разделения.'
    return body.get('data') or {}, None


async def separate_vocals(
    sep_type: str = 'separate_vocal',
    *,
    task_id: str = '',
    audio_id: str = '',
    audio_url: str = '',
    stem_name: str = '',
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/vocal-removal/generate + poll record-info."""
    if _is_cancelled(cancel_event):
        return None, 'Отменено.'
    payload: dict[str, Any] = {
        'type': sep_type,
        'callBackUrl': _PLACEHOLDER_CALLBACK,
    }
    if audio_url:
        payload['audioUrl'] = audio_url.strip()
    elif task_id and audio_id:
        payload['taskId'] = task_id.strip()
        payload['audioId'] = audio_id.strip()
    else:
        return None, 'Нужен либо audioUrl, либо taskId + audioId.'

    if sep_type == 'split_stem_advanced':
        if stem_name not in SUNO_STEM_NAMES:
            return None, f'Неизвестный инструмент: {stem_name}'
        payload['stemName'] = stem_name

    body, key, err = await _call_with_keys('POST', '/vocal-removal/generate', payload=payload)
    if err or not body or not key:
        return None, err or 'Не удалось запустить разделение.'
    sep_task_id = (body.get('data') or {}).get('taskId')
    if not sep_task_id:
        return None, 'Suno не вернул taskId для разделения.'

    waited = 0
    async with http_session() as session:
        while waited <= SUNO_POLL_TIMEOUT:
            if _is_cancelled(cancel_event):
                return None, 'Разделение отменено.'
            _, poll = await _get(session, '/vocal-removal/record-info', key, {'taskId': sep_task_id})
            data = poll.get('data') or {}
            flag = str(data.get('successFlag') or '')
            if flag == 'SUCCESS':
                resp = data.get('response') or {}
                origin_data = resp.get('originData') or []
                stems: list[dict] = []
                if origin_data:
                    for item in origin_data:
                        url = item.get('audio_url') or ''
                        if not url:
                            continue
                        raw = await _download_bytes(session, url, timeout=120)
                        stems.append({
                            'id': str(item.get('id') or ''),
                            'name': str(item.get('stem_type_group_name') or 'Stem'),
                            'url': url,
                            'duration': float(item.get('duration') or 0),
                            'audio': raw,
                        })
                else:
                    for field, label in _STEM_URL_FIELDS:
                        url = resp.get(field) or ''
                        if not url:
                            continue
                        raw = await _download_bytes(session, url, timeout=120)
                        stems.append({
                            'id': '',
                            'name': label,
                            'url': url,
                            'duration': 0.0,
                            'audio': raw,
                        })
                if not stems:
                    return None, 'Разделение завершилось, но стемы не найдены.'
                return {'task_id': sep_task_id, 'sep_type': sep_type, 'stems': stems}, None
            if flag.endswith('_FAILED') or flag == 'CALLBACK_EXCEPTION':
                return None, f"Ошибка разделения: {data.get('errorMessage') or flag}"
            if status_cb:
                try:
                    await status_cb(f'Разделяю дорожки… ({waited}с)')
                except Exception:
                    pass
            if await _wait_or_cancel(cancel_event, SUNO_POLL_INTERVAL):
                return None, 'Разделение отменено.'
            waited += SUNO_POLL_INTERVAL
    return None, 'Таймаут разделения стемов.'


# ── MIDI Generation & Pure-Python SMF Encoder (services.suno_midi) ───────
from services.suno_midi import (  # noqa: E402, F401
    _vlq,
    build_midi_bytes,
    generate_midi,
    get_midi_details,
)


# ── Music Video (MP4) ────────────────────────────────────────────────────

async def get_music_video_details(task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/mp4/record-info."""
    body, _, err = await _call_with_keys('GET', '/mp4/record-info', params={'taskId': task_id.strip()})
    if err or not body:
        return None, err or 'Не удалось получить статус видео.'
    return body.get('data') or {}, None


async def create_music_video(
    task_id: str,
    audio_id: str,
    *,
    author: str = '',
    domain_name: str = '',
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/mp4/generate + poll GET /api/v1/mp4/record-info."""
    if _is_cancelled(cancel_event):
        return None, 'Отменено.'
    payload: dict[str, Any] = {
        'taskId': task_id.strip(),
        'audioId': audio_id.strip(),
        'callBackUrl': _PLACEHOLDER_CALLBACK,
    }
    if author:
        payload['author'] = author.strip()[:50]
    if domain_name:
        payload['domainName'] = domain_name.strip()[:50]

    body, key, err = await _call_with_keys('POST', '/mp4/generate', payload=payload)
    if err or not body or not key:
        return None, err or 'Не удалось запустить создание видео.'
    mp4_task_id = (body.get('data') or {}).get('taskId')
    if not mp4_task_id:
        return None, 'Suno не вернул taskId для видео.'

    waited = 0
    async with http_session() as session:
        while waited <= SUNO_POLL_TIMEOUT:
            if _is_cancelled(cancel_event):
                return None, 'Создание видео отменено.'
            _, poll = await _get(session, '/mp4/record-info', key, {'taskId': mp4_task_id})
            data = poll.get('data') or {}
            flag = str(data.get('successFlag') or '')
            video_url = (data.get('response') or {}).get('videoUrl') or ''
            if flag == 'SUCCESS' and video_url:
                raw = await _download_bytes(session, video_url, timeout=180)
                return {'task_id': mp4_task_id, 'url': video_url, 'video': raw}, None
            if flag.endswith('_FAILED') or flag == 'CALLBACK_EXCEPTION':
                return None, f"Ошибка создания клипа: {data.get('errorMessage') or flag}"
            if status_cb:
                try:
                    await status_cb(f'Рендерю клип MP4… ({waited}с)')
                except Exception:
                    pass
            if await _wait_or_cancel(cancel_event, SUNO_POLL_INTERVAL):
                return None, 'Создание видео отменено.'
            waited += SUNO_POLL_INTERVAL
    return None, 'Таймаут создания MP4.'


# ── Suno Voice (Custom Singing Voice — extracted to services/suno_voices.py) ──

from services.suno_voices import (  # noqa: E402, F401
    _poll_voice_validate,
    voice_check_availability,
    voice_generate,
    voice_record_info,
    voice_regenerate,
    voice_validate,
    voice_validate_info,
)
