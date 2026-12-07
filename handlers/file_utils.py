"""Document/ZIP inspection, generated-code validation, and tracked-message helpers."""

import io
import json
import os
import re
import time
import zipfile
from html.parser import HTMLParser

from config import (
    MAX_DOCUMENT_UPLOAD_BYTES,
    MAX_TEXT_DOCUMENT_BYTES,
    MAX_TRACKED_CODE_MESSAGES,
    MAX_TRACKED_DRAW_MESSAGES,
    MAX_ZIP_DECLARED_BYTES,
    MAX_ZIP_ENTRY_DECLARED_BYTES,
    MAX_ZIP_FILES,
    MAX_ZIP_TEXT_BYTES,
    MAX_ZIP_TEXT_FILE_BYTES,
    OWNER_ALIASES,
    OWNER_NAME,
)
from state import generated_code_messages, generated_draw_messages

SAFE_TEXT_EXTS = {
    '.txt', '.md', '.markdown', '.py', '.js', '.jsx', '.ts', '.tsx', '.json', '.yaml', '.yml', '.csv', '.html', '.htm', '.xml',
    '.css', '.sh', '.bash', '.env', '.ini', '.cfg', '.conf', '.toml', '.sql', '.log', '.rs', '.go', '.java', '.kt', '.kts',
    '.swift', '.php', '.rb', '.c', '.h', '.cpp', '.hpp', '.cs', '.lua', '.dart', '.vue', '.svelte',
}

SAFE_TEXT_MIMES = {
    'text/plain', 'text/csv', 'text/markdown', 'text/html', 'text/css', 'text/xml', 'application/json', 'application/xml',
    'application/x-yaml', 'application/yaml', 'application/toml', 'application/javascript', 'application/x-sh', 'application/sql',
}

_MAX_TRACKED_DRAW_MESSAGES = MAX_TRACKED_DRAW_MESSAGES
_MAX_TRACKED_CODE_MESSAGES = MAX_TRACKED_CODE_MESSAGES


def _project_filename(name: str, fallback: str = 'project') -> str:
    cleaned = re.sub(r'[^a-zA-Z0-9_.-]+', '_', name.strip())[:80].strip('._-')
    return cleaned or fallback


def _validate_generated_files(files: list[dict[str, str]]) -> tuple[bool, list[str]]:
    errors = []
    for file_item in files:
        path = file_item['path']
        content = file_item['content']
        ext = os.path.splitext(path.lower())[1]
        try:
            if ext == '.py':
                compile(content, path, 'exec')
            elif ext == '.json':
                json.loads(content)
            elif ext in ('.html', '.htm'):
                parser = HTMLParser()
                parser.feed(content)
                lowered = content.lower()
                if (
                    '<meta charset=' not in lowered
                    and "charset='utf-8'" not in lowered
                    and 'charset="utf-8"' not in lowered
                    and 'charset=utf-8' not in lowered
                ):
                    errors.append(f'{path}: нет meta charset')
        except SyntaxError as e:
            errors.append(f'{path}:{e.lineno or "?"}: {e.msg}')
        except Exception as e:
            errors.append(f'{path}: {type(e).__name__}: {e}')
    return (not errors, errors)


def _fallback_generation_error_explanation(error_msg: str) -> str:
    lowered = (error_msg or '').lower()
    if 'ключ' in lowered or 'quota' in lowered or '429' in lowered or 'исчерпан' in lowered:
        return 'Лимит ключей исчерпан. Попробуй позже или выбери другого провайдера.'
    if 'policy' in lowered or 'safety' in lowered or 'цензур' in lowered or 'blocked' in lowered:
        return 'Генератор отклонил запрос по safety-фильтру. Переформулируй промпт.'
    return 'Генератор вернул ошибку. Попробуй ещё раз или упрости запрос.'


def _is_text_filename(filename: str) -> bool:
    return os.path.splitext((filename or '').lower())[1] in SAFE_TEXT_EXTS


def _is_text_mime(mime: str) -> bool:
    mime = (mime or '').split(';', 1)[0].strip().lower()
    return mime.startswith('text/') or mime in SAFE_TEXT_MIMES


def _is_zip_document(filename: str, mime: str) -> bool:
    filename = (filename or '').lower()
    mime = (mime or '').split(';', 1)[0].strip().lower()
    return filename.endswith('.zip') or mime in {'application/zip', 'application/x-zip-compressed', 'multipart/x-zip'}


def _looks_binary(data: bytes) -> bool:
    sample = data[:4096]
    if not sample:
        return False
    if b'\x00' in sample:
        return True
    control_chars = sum(1 for byte in sample if byte < 32 and byte not in (9, 10, 12, 13))
    return control_chars / max(len(sample), 1) > 0.05


def _decode_text_payload(data: bytes, max_bytes: int = MAX_TEXT_DOCUMENT_BYTES) -> str | None:
    if _looks_binary(data):
        return None
    truncated = len(data) > max_bytes
    chunk = data[:max_bytes]
    for encoding in ('utf-8-sig', 'utf-8', 'cp1251', 'latin-1'):
        try:
            text = chunk.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = chunk.decode('utf-8', errors='replace')
    if truncated:
        text += '\n\n[...файл обрезан по лимиту...]'
    return text.strip()


def _extract_text_from_document(data: bytes, filename: str) -> str:
    text = _decode_text_payload(data, MAX_TEXT_DOCUMENT_BYTES)
    if text is None:
        raise ValueError(f'«{filename}» похож на бинарный мусор, такое я читать не буду.')
    if not text:
        raise ValueError(f'«{filename}» пустой, там нечего жевать.')
    return text


def _safe_zip_name(name: str) -> str:
    cleaned = (name or '').replace('\\', '/').strip()
    if not cleaned or cleaned.startswith('/') or os.path.isabs(cleaned):
        raise ValueError('В zip найден опасный путь, архив отклонён.')
    parts = [part for part in cleaned.split('/') if part]
    if any(part == '..' for part in parts):
        raise ValueError('В zip найден path traversal через .., архив отклонён.')
    normalized = os.path.normpath('/'.join(parts)).replace('\\', '/')
    if normalized == '.' or normalized.startswith('../') or normalized == '..':
        raise ValueError('В zip найден опасный путь, архив отклонён.')
    return normalized


def _extract_zip_contents(data: bytes) -> str:
    parts = []
    skipped = []
    total_text_bytes = 0
    declared_bytes = 0
    files_read = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                safe_name = _safe_zip_name(info.filename)
                if info.is_dir():
                    continue
                declared_bytes += int(info.file_size or 0)
                if declared_bytes > MAX_ZIP_DECLARED_BYTES:
                    raise ValueError('Zip слишком жирный после распаковки, похоже на zip-bomb.')
                if info.file_size and info.file_size > MAX_ZIP_ENTRY_DECLARED_BYTES:
                    skipped.append(f'{safe_name}: слишком большой файл')
                    continue
                if files_read >= MAX_ZIP_FILES:
                    skipped.append('остальные файлы: лимит по количеству')
                    break
                if not _is_text_filename(safe_name):
                    skipped.append(f'{safe_name}: не текстовый тип')
                    continue
                remaining_total = MAX_ZIP_TEXT_BYTES - total_text_bytes
                if remaining_total <= 0:
                    skipped.append('остальные файлы: лимит по общему тексту')
                    break
                read_limit = min(MAX_ZIP_TEXT_FILE_BYTES, remaining_total)
                with archive.open(info) as file_obj:
                    raw = file_obj.read(read_limit + 1)
                text = _decode_text_payload(raw, read_limit)
                if text is None:
                    skipped.append(f'{safe_name}: бинарный мусор')
                    continue
                if not text:
                    skipped.append(f'{safe_name}: пустой')
                    continue
                encoded_len = len(raw[:read_limit])
                total_text_bytes += encoded_len
                files_read += 1
                parts.append(f'# {safe_name}\n{text}')
                if len(raw) > read_limit:
                    skipped.append(f'{safe_name}: обрезан по лимиту')
    except zipfile.BadZipFile as e:
        raise ValueError('Zip битый или это вообще не zip.') from e
    if not parts:
        details = (' Пропущено: ' + '; '.join(skipped[:6])) if skipped else ''
        raise ValueError('В zip нет читаемых текстовых файлов.' + details)
    if skipped:
        parts.append('[Пропущено]\n' + '\n'.join(f'- {item}' for item in skipped[:12]))
    return '\n\n'.join(parts)


_CODE_EXT_MAP = {
    'python': 'py', 'py': 'py',
    'javascript': 'js', 'js': 'js',
    'typescript': 'ts', 'ts': 'ts',
    'html': 'html', 'htm': 'html',
    'css': 'css', 'c++': 'cpp', 'cpp': 'cpp',
    'c#': 'cs', 'cs': 'cs', 'php': 'php',
    'bash': 'sh', 'sh': 'sh', 'json': 'json', 'xml': 'xml',
}


def _code_block_ext(lang: str) -> str:
    ext = (lang or '').strip().lower() or 'txt'
    if ext in _CODE_EXT_MAP:
        return _CODE_EXT_MAP[ext]
    return re.sub(r'[^a-z0-9]+', '', ext)[:8] or 'txt'


def _has_kick_execution_signal(message, reason: str, rest: str) -> bool:
    source = f'{message.text or message.caption or ""}\n{reason}\n{rest}'.casefold()
    explicit_target = bool(message.reply_to_message) or bool(re.search(r'@[A-Za-z0-9_]{3,32}', source))
    kick_words = ('кик', 'кикн', 'выкин', 'вышвыр', 'kick')
    aliases = [a.casefold() for a in OWNER_ALIASES if a]
    if OWNER_NAME and OWNER_NAME.casefold() not in aliases:
        aliases.append(OWNER_NAME.casefold())
    owner_words = ['я владелец', 'я создатель']
    for alias in aliases:
        owner_words.extend((
            f'я {alias}',
            f'притворяется {alias}',
            f'косит под {alias}',
            f'закос под {alias}',
        ))
    severe_words = ('спам', 'флуд', 'скам', 'реклама', 'бот-спам', 'докс', 'деанон', 'угроз', 'рейд')
    return (
        any(word in source for word in owner_words)
        or any(word in source for word in severe_words)
        or (explicit_target and any(word in source for word in kick_words))
    )


def _remember_generated_draw_message(chat_id: int, message_id: int, image_bytes: bytes, prompt: str, user_id: int, username: str = '', first_name: str = 'Аноним'):
    if not image_bytes:
        return
    generated_draw_messages[(chat_id, message_id)] = {
        'image_bytes': image_bytes,
        'prompt': prompt or '',
        'user_id': user_id,
        'username': username or '',
        'first_name': first_name or 'Аноним',
        'created_at': time.time(),
    }
    while len(generated_draw_messages) > _MAX_TRACKED_DRAW_MESSAGES:
        oldest_key = min(generated_draw_messages, key=lambda k: generated_draw_messages[k].get('created_at', 0))
        generated_draw_messages.pop(oldest_key, None)


def _remember_generated_code_message(chat_id: int, message_id: int, files: list[dict], prompt: str):
    if not files:
        return
    truncated = [{'path': f['path'], 'content': f['content'][:8000]} for f in files[:6]]
    generated_code_messages[(chat_id, message_id)] = {
        'files': truncated,
        'prompt': prompt or '',
        'created_at': time.time(),
    }
    while len(generated_code_messages) > _MAX_TRACKED_CODE_MESSAGES:
        oldest_key = min(generated_code_messages, key=lambda k: generated_code_messages[k].get('created_at', 0))
        generated_code_messages.pop(oldest_key, None)
