"""Suno music editing, transformation, sounds, speech, record info & credits endpoints."""

from typing import Any, Optional, Tuple

from utils import http_session

SUNO_SOUND_KEYS = (
    'Any',
    'Cm', 'C#m', 'Dm', 'D#m', 'Em', 'Fm', 'F#m', 'Gm', 'G#m', 'Am', 'A#m', 'Bm',
    'C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B',
)


async def extend_suno(
    audio_id: str,
    *,
    task_id: str = '',
    model_key: str = 'V6',
    cfg: Optional[dict] = None,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/generate/extend — extend an existing track."""
    import services.suno_service as _suno

    model_id = _suno.resolve_model_id(model_key) or 'V6'
    cfg = cfg or {}
    instrumental = str(cfg.get('instrumental', '0')) == '1'
    payload: dict[str, Any] = {
        'audioId': audio_id,
        'model': model_id,
        'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
        'instrumental': instrumental,
    }
    if task_id:
        payload['taskId'] = task_id
    if cfg.get('continue_at') is not None and float(cfg['continue_at']) > 0:
        payload['continueAt'] = round(float(cfg['continue_at']), 2)
    if cfg.get('lyrics') and not instrumental:
        payload['lyrics'] = str(cfg['lyrics'])[:5000]
    if cfg.get('style'):
        payload['style'] = str(cfg['style'])[:1000]
    if cfg.get('title'):
        payload['title'] = str(cfg['title'])[:100]
    if cfg.get('neg'):
        payload['negativeTags'] = str(cfg['neg'])[:1000]
    _suno._apply_common_controls(payload, cfg, allow_duration=False, model_id=model_id)
    return await _suno._submit_and_await_music('/generate/extend', payload, status_cb=status_cb, cancel_event=cancel_event)


async def upload_cover_suno(
    *,
    upload_url: str = '',
    task_id: str = '',
    audio_id: str = '',
    model_key: str = 'V6',
    cfg: Optional[dict] = None,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/generate/upload-cover — restyle uploaded audio or existing track."""
    import services.suno_service as _suno

    model_id = _suno.resolve_model_id(model_key) or 'V6'
    cfg = cfg or {}
    instrumental = str(cfg.get('instrumental', '0')) == '1'
    payload: dict[str, Any] = {
        'model': model_id,
        'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
        'instrumental': instrumental,
    }
    if upload_url:
        payload['uploadUrl'] = upload_url
    elif task_id and audio_id:
        payload['taskId'] = task_id
        payload['audioId'] = audio_id
    else:
        return None, 'Нужен либо uploadUrl, либо taskId + audioId.'

    if cfg.get('lyrics') and not instrumental:
        payload['lyrics'] = str(cfg['lyrics'])[:5000]
    if cfg.get('style'):
        payload['style'] = str(cfg['style'])[:1000]
    if cfg.get('title'):
        payload['title'] = str(cfg['title'])[:80]
    if cfg.get('neg'):
        payload['negativeTags'] = str(cfg['neg'])[:1000]
    _suno._apply_common_controls(payload, cfg, allow_duration=True, model_id=model_id)
    return await _suno._submit_and_await_music('/generate/upload-cover', payload, status_cb=status_cb, cancel_event=cancel_event)


async def upload_extend_suno(
    upload_url: str,
    *,
    model_key: str = 'V6',
    cfg: Optional[dict] = None,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/generate/upload-extend — upload audio and extend in same style."""
    import services.suno_service as _suno

    model_id = _suno.resolve_model_id(model_key) or 'V6'
    cfg = cfg or {}
    instrumental = str(cfg.get('instrumental', '0')) == '1'
    payload: dict[str, Any] = {
        'uploadUrl': upload_url,
        'model': model_id,
        'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
        'instrumental': instrumental,
    }
    if cfg.get('continue_at') is not None and float(cfg['continue_at']) > 0:
        payload['continueAt'] = round(float(cfg['continue_at']), 2)
    if cfg.get('lyrics') and not instrumental:
        payload['lyrics'] = str(cfg['lyrics'])[:5000]
    if cfg.get('style'):
        payload['style'] = str(cfg['style'])[:1000]
    if cfg.get('title'):
        payload['title'] = str(cfg['title'])[:100]
    if cfg.get('neg'):
        payload['negativeTags'] = str(cfg['neg'])[:1000]
    _suno._apply_common_controls(payload, cfg, allow_duration=False, model_id=model_id)
    return await _suno._submit_and_await_music('/generate/upload-extend', payload, status_cb=status_cb, cancel_event=cancel_event)


async def add_instrumental_suno(
    upload_url: str,
    title: str,
    tags: str,
    negative_tags: str,
    *,
    model_key: str = 'V6',
    cfg: Optional[dict] = None,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/generate/add-instrumental — add backing music to vocal/melody."""
    import services.suno_service as _suno

    model_id = _suno.resolve_model_id(model_key) or 'V6'
    cfg = cfg or {}
    payload: dict[str, Any] = {
        'uploadUrl': upload_url,
        'title': (title or 'Instrumental')[:80],
        'tags': (tags or 'modern pop, clean mix')[:1000],
        'negativeTags': (negative_tags or 'noise, distortion')[:1000],
        'model': model_id,
        'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
    }
    if cfg.get('lyrics'):
        payload['lyrics'] = str(cfg['lyrics'])[:5000]
    _suno._apply_common_controls(payload, cfg, allow_duration=False, model_id=model_id)
    return await _suno._submit_and_await_music('/generate/add-instrumental', payload, status_cb=status_cb, cancel_event=cancel_event)


async def add_vocals_suno(
    upload_url: str,
    title: str,
    style: str,
    negative_tags: str,
    *,
    lyrics: str = '',
    model_key: str = 'V6',
    cfg: Optional[dict] = None,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/generate/add-vocals — layer AI vocals onto instrumental."""
    import services.suno_service as _suno

    model_id = _suno.resolve_model_id(model_key) or 'V6'
    cfg = cfg or {}
    payload: dict[str, Any] = {
        'uploadUrl': upload_url,
        'title': (title or 'Vocals')[:80],
        'style': (style or 'pop, expressive vocals')[:1000],
        'negativeTags': (negative_tags or 'harsh noise')[:1000],
        'model': model_id,
        'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
    }
    lyr = (lyrics or cfg.get('lyrics') or '').strip()
    if lyr:
        payload['lyrics'] = lyr[:5000]
        payload['prompt'] = lyr[:5000]
    _suno._apply_common_controls(payload, cfg, allow_duration=False, model_id=model_id)
    return await _suno._submit_and_await_music('/generate/add-vocals', payload, status_cb=status_cb, cancel_event=cancel_event)


async def replace_section_suno(
    *,
    infill_start_s: float,
    infill_end_s: float,
    prompt: str,
    full_lyrics: str,
    tags: str,
    title: str,
    task_id: str = '',
    audio_id: str = '',
    upload_url: str = '',
    model_key: str = 'V6',
    cfg: Optional[dict] = None,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/generate/replace-section — replace >=10s segment (infill)."""
    import services.suno_service as _suno

    start_s = round(float(infill_start_s), 2)
    end_s = round(float(infill_end_s), 2)
    if end_s - start_s < 10.0:
        return None, 'Интервал замены должен быть не меньше 10 секунд.'

    cfg = cfg or {}
    payload: dict[str, Any] = {
        'prompt': (prompt or '')[:5000],
        'fullLyrics': (full_lyrics or prompt or '')[:5000],
        'tags': (tags or 'pop')[:1000],
        'title': (title or 'Edited Track')[:80],
        'infillStartS': start_s,
        'infillEndS': end_s,
        'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
    }
    if cfg.get('lyrics'):
        payload['lyrics'] = str(cfg['lyrics'])[:5000]
    if cfg.get('neg'):
        payload['negativeTags'] = str(cfg['neg'])[:1000]

    if upload_url:
        model_id = _suno.resolve_model_id(model_key) or 'V6'
        payload['uploadUrl'] = upload_url
        payload['model'] = model_id
    elif task_id and audio_id:
        payload['taskId'] = task_id
        payload['audioId'] = audio_id
        model_id = 'V6'
    else:
        return None, 'Нужен либо uploadUrl, либо taskId + audioId.'

    _suno._apply_common_controls(payload, cfg, allow_duration=False, model_id=model_id)
    return await _suno._submit_and_await_music('/generate/replace-section', payload, status_cb=status_cb, cancel_event=cancel_event)


async def mashup_suno(
    upload_urls: list[str],
    *,
    model_key: str = 'V6',
    cfg: Optional[dict] = None,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/generate/mashup — mix 2 uploaded audio files."""
    import services.suno_service as _suno

    if len(upload_urls) < 2:
        return None, 'Для мэшапа нужны 2 аудиофайла.'
    model_id = _suno.resolve_model_id(model_key) or 'V6'
    cfg = cfg or {}
    payload: dict[str, Any] = {
        'uploadUrlList': upload_urls[:2],
        'model': model_id,
        'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
    }
    if cfg.get('lyrics'):
        payload['lyrics'] = str(cfg['lyrics'])[:5000]
    if cfg.get('style'):
        payload['style'] = str(cfg['style'])[:1000]
    if cfg.get('title'):
        payload['title'] = str(cfg['title'])[:80]
    _suno._apply_common_controls(payload, cfg, allow_duration=True, model_id=model_id)
    return await _suno._submit_and_await_music('/generate/mashup', payload, status_cb=status_cb, cancel_event=cancel_event)


async def generate_persona(
    task_id: str,
    audio_id: str,
    name: str,
    description: str,
    *,
    vocal_start: float = 0.0,
    vocal_end: float = 30.0,
    style: str = '',
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/generate/generate-persona — create reusable style persona."""
    import services.suno_service as _suno

    payload: dict[str, Any] = {
        'taskId': task_id,
        'audioId': audio_id,
        'name': name[:80],
        'description': description[:500],
        'vocalStart': max(0.0, float(vocal_start)),
        'vocalEnd': max(float(vocal_start) + 1.0, float(vocal_end)),
    }
    if style:
        payload['style'] = style[:200]
    body, _, err = await _suno._call_with_keys('POST', '/generate/generate-persona', payload=payload)
    if err or not body:
        return None, err or 'Не удалось создать персону.'
    return body.get('data') or {}, None


async def generate_sounds(
    prompt: str,
    *,
    model_key: str = 'V6',
    sound_loop: bool = False,
    sound_tempo: Optional[int] = None,
    sound_key: str = 'Any',
    grab_lyrics: bool = False,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/generate/sounds — SFX, loops, ambient sounds."""
    import services.suno_service as _suno

    model_id = _suno.resolve_model_id(model_key) or 'V6'
    payload: dict[str, Any] = {
        'prompt': (prompt or '').strip()[:500],
        'model': model_id,
        'soundLoop': bool(sound_loop),
        'soundKey': sound_key if sound_key in SUNO_SOUND_KEYS else 'Any',
        'grabLyrics': bool(grab_lyrics),
        'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
    }
    if sound_tempo is not None and 1 <= int(sound_tempo) <= 300:
        payload['soundTempo'] = int(sound_tempo)
    return await _suno._submit_and_await_music('/generate/sounds', payload, status_cb=status_cb, cancel_event=cancel_event)


async def generate_speech(
    *,
    custom_mode: bool = False,
    prompt: str = '',
    script: str = '',
    tone: str = '',
    variety: Optional[int] = None,
    vocal_gender: str = '',
    background_music: Optional[bool] = None,
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[list[dict]], Optional[str]]:
    """POST /api/v1/generate/speech — expressive spoken audio (V6 Mini)."""
    import services.suno_service as _suno

    if not custom_mode:
        clean_prompt = (prompt or '').strip()[:3000]
        if not clean_prompt:
            return None, 'Укажи описание сцены (prompt).'
        payload: dict[str, Any] = {
            'customMode': False,
            'prompt': clean_prompt,
            'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
        }
    else:
        clean_script = (script or '').strip()[:5000]
        if not clean_script:
            return None, 'Укажи текст речи (script).'
        payload = {
            'customMode': True,
            'script': clean_script,
            'callBackUrl': _suno._PLACEHOLDER_CALLBACK,
        }
        if tone and tone.strip():
            payload['tone'] = tone.strip()[:1000]
        if variety is not None:
            payload['variety'] = max(0, min(4, int(variety)))
        if vocal_gender in ('m', 'f'):
            payload['vocalGender'] = vocal_gender
        if background_music is not None:
            payload['backgroundMusic'] = bool(background_music)
    return await _suno._submit_and_await_music('/generate/speech', payload, status_cb=status_cb, cancel_event=cancel_event)


async def get_music_record_info(task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/generate/record-info — inspect any music/sound/speech task."""
    import services.suno_service as _suno

    body, _, err = await _suno._call_with_keys('GET', '/generate/record-info', params={'taskId': task_id.strip()})
    if err or not body:
        return None, err or 'Не удалось получить статус задачи.'
    return body.get('data') or {}, None


async def get_remaining_credits() -> Tuple[Optional[list[dict]], Optional[str]]:
    """GET /api/v1/generate/credit — check credits across all live Suno keys."""
    import services.suno_service as _suno

    keys = await _suno.load_suno_keys()
    if not keys:
        return None, 'Нет живых ключей Suno в KeyHunter.'
    results: list[dict] = []
    async with http_session() as session:
        for key in keys:
            try:
                _, body = await _suno._get(session, '/generate/credit', key)
                if body.get('code') == 200:
                    results.append({'key': f'{key[:8]}…{key[-4:]}', 'credits': int(body.get('data') or 0), 'ok': True})
                else:
                    results.append({
                        'key': f'{key[:8]}…{key[-4:]}', 'credits': None, 'ok': False,
                        'error': body.get('msg') or str(body.get('code')),
                    })
            except Exception as e:
                results.append({
                    'key': f'{key[:8]}…{key[-4:]}', 'credits': None, 'ok': False,
                    'error': f'{type(e).__name__}: {e}',
                })
    return results, None
