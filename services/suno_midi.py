"""Suno MIDI generation endpoint & pure-Python Standard MIDI File (Format 1) encoder."""

import struct
from typing import Any, Optional, Tuple

from utils import http_session


def _vlq(val: int) -> bytes:
    """Encode non-negative integer as MIDI Variable-Length Quantity."""
    val = max(0, int(val))
    out = [val & 0x7F]
    val >>= 7
    while val:
        out.append((val & 0x7F) | 0x80)
        val >>= 7
    return bytes(reversed(out))


def build_midi_bytes(midi_data: dict, ppqn: int = 480, bpm: int = 120) -> bytes:
    """Encode Suno midiData into a playable Standard MIDI File (Format 1)."""
    instruments = (midi_data or {}).get('instruments') or []
    tempo_us = int(60_000_000 / max(20, bpm))
    ticks_per_sec = ppqn * (bpm / 60.0)

    tracks_raw: list[bytes] = []
    t0 = bytearray()
    t0 += b'\x00\xff\x51\x03' + tempo_us.to_bytes(3, 'big')
    t0 += b'\x00\xff\x2f\x00'
    tracks_raw.append(bytes(t0))

    for idx, inst in enumerate(instruments):
        name = str(inst.get('name') or f'Track {idx + 1}')
        is_drums = 'drum' in name.lower() or 'perc' in name.lower()
        channel = 9 if is_drums else (idx % 15 if idx % 15 < 9 else (idx % 15) + 1)
        events: list[tuple[int, int, bytes]] = []
        for note in inst.get('notes') or []:
            try:
                pitch = max(0, min(127, int(note.get('pitch', 60))))
                start_s = max(0.0, float(note.get('start', 0.0)))
                end_s = max(start_s + 0.02, float(note.get('end', start_s + 0.1)))
                vel_f = float(note.get('velocity', 0.8))
                vel = max(1, min(127, int(round(vel_f * 127)) if vel_f <= 1.0 else int(vel_f)))
            except (TypeError, ValueError):
                continue
            on_tick = int(round(start_s * ticks_per_sec))
            off_tick = max(on_tick + 1, int(round(end_s * ticks_per_sec)))
            events.append((on_tick, 1, bytes([0x90 | channel, pitch, vel])))
            events.append((off_tick, 0, bytes([0x80 | channel, pitch, 0])))

        events.sort(key=lambda e: (e[0], e[1]))
        buf = bytearray()
        name_bytes = name.encode('utf-8')[:64]
        buf += b'\x00\xff\x03' + _vlq(len(name_bytes)) + name_bytes
        last_tick = 0
        for tick, _, msg in events:
            buf += _vlq(tick - last_tick) + msg
            last_tick = tick
        buf += b'\x00\xff\x2f\x00'
        tracks_raw.append(bytes(buf))

    header = b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks_raw), ppqn)
    body = b''.join(b'MTrk' + struct.pack('>I', len(t)) + t for t in tracks_raw)
    return header + body


async def get_midi_details(task_id: str) -> Tuple[Optional[dict], Optional[str]]:
    """GET /api/v1/midi/record-info."""
    import services.suno_extra as _extra

    body, _, err = await _extra._call_with_keys('GET', '/midi/record-info', params={'taskId': task_id.strip()})
    if err or not body:
        return None, err or 'Не удалось получить статус MIDI.'
    return body.get('data') or {}, None


async def generate_midi(
    sep_task_id: str,
    *,
    audio_id: str = '',
    status_cb=None,
    cancel_event=None,
) -> Tuple[Optional[dict], Optional[str]]:
    """POST /api/v1/midi/generate + poll GET /api/v1/midi/record-info."""
    import services.suno_extra as _extra

    if _extra._is_cancelled(cancel_event):
        return None, 'Отменено.'
    payload: dict[str, Any] = {
        'taskId': sep_task_id.strip(),
        'callBackUrl': _extra._PLACEHOLDER_CALLBACK,
    }
    if audio_id:
        payload['audioId'] = audio_id.strip()

    body, key, err = await _extra._call_with_keys('POST', '/midi/generate', payload=payload)
    if err or not body or not key:
        return None, err or 'Не удалось запустить генерацию MIDI.'
    midi_task_id = (body.get('data') or {}).get('taskId')
    if not midi_task_id:
        return None, 'Suno не вернул taskId для MIDI.'

    waited = 0
    async with http_session() as session:
        while waited <= 300:
            if _extra._is_cancelled(cancel_event):
                return None, 'Генерация MIDI отменена.'
            _, poll = await _extra._get(session, '/midi/record-info', key, {'taskId': midi_task_id})
            data = poll.get('data') or {}
            flag = data.get('successFlag')
            if flag == 1 or str(flag).upper() == 'SUCCESS':
                midi_data = data.get('midiData') or {}
                midi_bytes = build_midi_bytes(midi_data)
                return {
                    'task_id': midi_task_id,
                    'midi_data': midi_data,
                    'midi_bytes': midi_bytes,
                }, None
            if flag in (2, 3) or str(flag).endswith('_FAILED'):
                return None, f"Ошибка MIDI: {data.get('errorMessage') or f'flag={flag}'}"
            if status_cb:
                try:
                    await status_cb(f'Извлекаю MIDI-ноты… ({waited}с)')
                except Exception:
                    pass
            if await _extra._wait_or_cancel(cancel_event, 4):
                return None, 'Генерация MIDI отменена.'
            waited += 4
    return None, 'Таймаут генерации MIDI.'
