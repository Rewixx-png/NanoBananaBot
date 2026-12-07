"""Suno File Upload API endpoints (stream, base64, remote URL; TTL 3 days)."""

import base64
from typing import Any, Optional, Tuple

import aiohttp

from config import SUNO_UPLOAD_BASE_URL
from utils import http_session


async def upload_file_stream(
    data: bytes,
    filename: str,
    upload_path: str = 'suno/uploads',
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/file-stream-upload — multipart upload (TTL 3 days)."""
    import services.suno_service as _suno

    keys = await _suno.load_suno_keys()
    if not keys:
        return None, 'Нет живых ключей Suno для загрузки файла.'

    last_err = 'Не удалось загрузить файл.'
    async with http_session() as session:
        for key in keys:
            form = aiohttp.FormData()
            form.add_field('file', data, filename=filename)
            form.add_field('uploadPath', upload_path.strip('/'))
            form.add_field('fileName', filename)
            headers = {'Authorization': f'Bearer {key}', 'User-Agent': _suno._USER_AGENT}
            try:
                async with session.post(
                    f'{SUNO_UPLOAD_BASE_URL}/api/file-stream-upload',
                    data=form,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=180),
                ) as resp:
                    body: dict[str, Any]
                    try:
                        body = await resp.json()
                    except Exception:
                        body = {'msg': (await resp.text())[:200]}
            except Exception as e:
                last_err = f'{type(e).__name__}: {e}'
                continue

            if body.get('code') == 200 or body.get('success') is True:
                info = body.get('data')
                if isinstance(info, dict) and info.get('downloadUrl'):
                    return info, None
            code = body.get('code')
            last_err = str(body.get('msg') or _suno._code_msg(code, f'код {code}'))
            if code == 401:
                await _suno.remove_key(key)
            elif code not in _suno._KEY_ERRORS:
                break
    return None, f'Ошибка загрузки файла: {last_err}'


async def upload_file_base64(
    data: bytes | str,
    filename: str,
    upload_path: str = 'suno/uploads',
    mime_type: Optional[str] = None,
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/file-base64-upload — base64/data-URL upload (TTL 3 days)."""
    import services.suno_service as _suno

    if isinstance(data, bytes):
        b64 = base64.b64encode(data).decode('ascii')
        if mime_type:
            b64 = f'data:{mime_type};base64,{b64}'
    else:
        b64 = data
    payload: dict[str, Any] = {
        'base64Data': b64,
        'uploadPath': upload_path.strip('/'),
    }
    if filename:
        payload['fileName'] = filename
    body, _, err = await _suno._call_with_keys(
        'POST', '/api/file-base64-upload',
        payload=payload, base_url=SUNO_UPLOAD_BASE_URL, timeout=120,
    )
    if err or not body:
        return None, err or 'Не удалось загрузить base64.'
    info = body.get('data') or {}
    if not info.get('downloadUrl'):
        return None, 'Сервер загрузки не вернул downloadUrl.'
    return info, None


async def upload_file_url(
    file_url: str,
    upload_path: str = 'suno/uploads',
    file_name: Optional[str] = None,
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/file-url-upload — import remote HTTP(S) file (TTL 3 days)."""
    import services.suno_service as _suno

    payload: dict[str, Any] = {
        'fileUrl': file_url.strip(),
        'uploadPath': upload_path.strip('/'),
    }
    if file_name:
        payload['fileName'] = file_name
    body, _, err = await _suno._call_with_keys(
        'POST', '/api/file-url-upload',
        payload=payload, base_url=SUNO_UPLOAD_BASE_URL, timeout=120,
    )
    if err or not body:
        return None, err or 'Не удалось загрузить файл по URL.'
    info = body.get('data') or {}
    if not info.get('downloadUrl'):
        return None, 'Сервер загрузки не вернул downloadUrl.'
    return info, None
