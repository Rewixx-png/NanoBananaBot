"""Handler for /r34 command — scalable booru search with live progress, low-RAM disk streaming, album chunking & ZIP packaging."""

import asyncio
import itertools
import logging
import os
import re
import tempfile
import time
import zipfile

import aiohttp
from aiogram import types
from aiogram.filters import Command
from aiogram.types import FSInputFile, InputMediaPhoto

from state import TTLDict, register_ttl_store
from config import (
    R34_ALBUM_DELAY,
    R34_ALBUM_SIZE,
    R34_COOLDOWN_SECONDS,
    R34_DOWNLOAD_CONCURRENCY,
    R34_MAX_COUNT,
    R34_TOTAL_TIMEOUT,
    R34_ZIP_MAX_BYTES,
    R34_ZIP_THRESHOLD,
)
from handlers.common import safe_send
from handlers.media_gen import media_router
from services.r34_service import download_image_to_file, search_r34

logger = logging.getLogger(__name__)

_active_r34_users: set[int] = set()
_user_r34_cooldowns: dict[int, float] = register_ttl_store(TTLDict(ttl=3600, max_size=2000))


def _progress_bar(done: int, total: int, width: int = 10) -> str:
    ratio = min(1.0, max(0.0, done / max(1, total)))
    filled = int(round(ratio * width))
    return '█' * filled + '░' * (width - filled)


def _format_mb(num_bytes: int) -> str:
    return f'{num_bytes / (1024 * 1024):.1f} МБ'


def _parse_r34_args(raw_text: str, max_count: int | None = None) -> tuple[str, int, bool]:
    """Parse `/r34 <tag> [count] [zip]` in any suffix order."""
    cap = max(1, int(max_count if max_count is not None else R34_MAX_COUNT))
    text = re.sub(r'^/r34(?:@\w+)?\b', '', raw_text or '', flags=re.IGNORECASE).strip()
    if not text:
        return '', 3, False

    tokens = text.split()
    count: int | None = None
    force_zip = False

    while len(tokens) > 1:
        tail = tokens[-1]
        tail_low = tail.lower()
        if not force_zip and tail_low in ('zip', '--zip', '-z'):
            force_zip = True
            tokens.pop()
            continue
        if count is None and tail.isdigit():
            count = max(1, min(int(tail), cap))
            tokens.pop()
            continue
        break

    tag = ' '.join(tokens).strip()[:80]
    return tag, (count if count is not None else 3), force_zip


class _StatusUpdater:
    """Throttled Telegram status editor so live progress updates never trigger flood control."""

    def __init__(self, msg: types.Message, min_interval: float = 2.0):
        self._msg = msg
        self._min_interval = min_interval
        self._last_text = ''
        self._last_ts = 0.0

    async def update(self, text: str, *, force: bool = False) -> None:
        if not self._msg or not text or text == self._last_text:
            return
        now = time.monotonic()
        if not force and (now - self._last_ts) < self._min_interval:
            return
        try:
            await self._msg.edit_text(text)
            self._last_text = text
            self._last_ts = time.monotonic()
        except Exception:
            pass

    async def delete(self) -> None:
        if not self._msg:
            return
        try:
            await self._msg.delete()
        except Exception:
            pass


def _safe_unlink(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _build_zip_parts(
    downloaded: list[tuple[str, str, str, int]],
    tmpdir: str,
    safe_slug: str,
    max_zip_bytes: int,
) -> list[tuple[str, str, int, int, list[str]]]:
    """Pack temp JPEG files into one or more ZIP_STORED archives <= max_zip_bytes on disk.

    Deletes each source JPEG right after writing it into the archive to keep disk usage minimal.
    Returns list of (zip_path, display_filename, item_count, zip_size_bytes, sources).
    """
    limit = max(2 * 1024 * 1024, int(max_zip_bytes))
    raw_parts: list[tuple[str, int, int, list[str]]] = []

    part_idx = 1
    zip_path = os.path.join(tmpdir, f'pack_{part_idx}.zip')
    zf = zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_STORED)
    part_bytes = 0
    part_count = 0
    part_sources: list[str] = []

    try:
        for source, file_path, arcname, size_bytes in downloaded:
            if not os.path.exists(file_path):
                continue
            entry_overhead = size_bytes + 256
            if part_count > 0 and (part_bytes + entry_overhead) > limit:
                zf.close()
                raw_parts.append((zip_path, part_count, os.path.getsize(zip_path), part_sources))
                part_idx += 1
                zip_path = os.path.join(tmpdir, f'pack_{part_idx}.zip')
                zf = zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_STORED)
                part_bytes = 0
                part_count = 0
                part_sources = []

            zf.write(file_path, arcname=arcname)
            _safe_unlink(file_path)
            part_bytes += entry_overhead
            part_count += 1
            part_sources.append(source)
    finally:
        zf.close()

    if part_count > 0 and os.path.exists(zip_path):
        raw_parts.append((zip_path, part_count, os.path.getsize(zip_path), part_sources))
    else:
        _safe_unlink(zip_path)

    total_parts = len(raw_parts)
    total_items = sum(p[1] for p in raw_parts)
    parts: list[tuple[str, str, int, int, list[str]]] = []
    for idx, (path, item_count, zsize, srcs) in enumerate(raw_parts, start=1):
        if total_parts == 1:
            display_name = f'r34_{safe_slug}_{total_items}.zip'
        else:
            display_name = f'r34_{safe_slug}_part{idx}_of_{total_parts}.zip'
        parts.append((path, display_name, item_count, zsize, srcs))
    return parts


async def _download_candidates_to_disk(
    results: list[tuple[str, str]],
    target_count: int,
    tmpdir: str,
    safe_slug: str,
    tag: str,
    status: _StatusUpdater,
) -> tuple[list[tuple[str, str, str, int]], int]:
    """Download up to target_count valid normalized JPEGs to tmpdir with bounded concurrency."""
    found_total = len(results)
    effective_target = min(target_count, found_total)
    concurrency = max(1, min(R34_DOWNLOAD_CONCURRENCY, effective_target))
    download_timeout = min(240, max(45, effective_target * 3))

    url_iter = iter(results)
    file_seq = itertools.count(1)
    downloaded: list[tuple[str, str, str, int]] = []
    failed_count = 0
    done_event = asyncio.Event()

    def _status_text() -> str:
        bar = _progress_bar(len(downloaded), effective_target)
        extra = f' | пропущено: {failed_count}' if failed_count else ''
        return (
            f'18+ Найдено {found_total} ссылок по «{tag}»\n'
            f'Загрузка: [{bar}] {len(downloaded)}/{effective_target}{extra}'
        )

    await status.update(_status_text(), force=True)

    connector = aiohttp.TCPConnector(limit=concurrency * 2)
    async with aiohttp.ClientSession(connector=connector) as session:
        async def _worker() -> None:
            nonlocal failed_count
            while not done_event.is_set():
                try:
                    source, url = next(url_iter)
                except StopIteration:
                    return
                if len(downloaded) >= effective_target:
                    done_event.set()
                    return
                idx = next(file_seq)
                filename = f'r34_{safe_slug}_{idx:03d}.jpg'
                dest_path = os.path.join(tmpdir, filename)
                size = await download_image_to_file(session, url, dest_path)
                if size is None:
                    _safe_unlink(dest_path)
                    failed_count += 1
                    await status.update(_status_text())
                    continue
                if len(downloaded) >= effective_target:
                    _safe_unlink(dest_path)
                    done_event.set()
                    return
                downloaded.append((source, dest_path, filename, size))
                reached = len(downloaded) >= effective_target
                if reached:
                    done_event.set()
                await status.update(_status_text(), force=reached)

        async def _wait_all_workers() -> None:
            await asyncio.gather(*workers, return_exceptions=True)

        workers = [asyncio.create_task(_worker()) for _ in range(concurrency)]
        all_workers = asyncio.create_task(_wait_all_workers())
        done_waiter = asyncio.create_task(done_event.wait())
        try:
            await asyncio.wait(
                {all_workers, done_waiter},
                timeout=download_timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            done_waiter.cancel()
            for w in workers:
                if not w.done():
                    w.cancel()
            all_workers.cancel()
            await asyncio.gather(*workers, done_waiter, all_workers, return_exceptions=True)

    return downloaded, failed_count


async def _send_as_albums(
    message: types.Message,
    downloaded: list[tuple[str, str, str, int]],
    tag: str,
    requested_count: int,
    reply_kwargs: dict,
    status: _StatusUpdater,
) -> int:
    """Send downloaded files from disk in Telegram-safe album chunks (<=10 per group)."""
    total = len(downloaded)
    chunk_size = max(2, min(R34_ALBUM_SIZE, 10))
    chunks = [downloaded[i:i + chunk_size] for i in range(0, total, chunk_size)]
    total_chunks = len(chunks)
    sent_count = 0

    for chunk_idx, chunk in enumerate(chunks, start=1):
        chunk_sources = ', '.join(dict.fromkeys(src for src, _, _, _ in chunk))
        if total_chunks == 1:
            count_note = f'{total} из {requested_count}' if total < requested_count else f'{total}'
            caption = f'18+ {tag} ({count_note} шт.): {chunk_sources}'[:1024]
            await status.update(f'18+ Отправляю {total} фото «{tag}»...', force=True)
        else:
            caption = f'18+ {tag} (альбом {chunk_idx}/{total_chunks}): {chunk_sources}'[:1024]
            await status.update(
                f'18+ Отправляю альбом {chunk_idx}/{total_chunks} ({sent_count + len(chunk)}/{total} фото)...',
                force=True,
            )

        if len(chunk) == 1:
            _, path, filename, _ = chunk[0]
            try:
                await safe_send(
                    message.reply_photo,
                    photo=FSInputFile(path, filename=filename),
                    caption=caption,
                    **reply_kwargs,
                )
                sent_count += 1
            except Exception as e:
                logger.warning(f'Failed to send single r34 photo: {e}')
            finally:
                _safe_unlink(path)
        else:
            album = [
                InputMediaPhoto(
                    media=FSInputFile(path, filename=filename),
                    caption=caption if i == 0 else None,
                )
                for i, (_, path, filename, _) in enumerate(chunk)
            ]
            try:
                await safe_send(message.reply_media_group, media=album, **reply_kwargs)
                sent_count += len(chunk)
            except Exception as e:
                logger.warning(f'Failed to send r34 album {chunk_idx}/{total_chunks}, falling back to single photos: {e}')
                for i, (_, path, filename, _) in enumerate(chunk):
                    try:
                        await safe_send(
                            message.bot.send_photo,
                            chat_id=message.chat.id,
                            photo=FSInputFile(path, filename=filename),
                            caption=caption if i == 0 else None,
                            reply_to_message_id=message.message_id,
                            **reply_kwargs,
                        )
                        sent_count += 1
                        if i + 1 < len(chunk):
                            await asyncio.sleep(0.4)
                    except Exception as single_err:
                        logger.warning(f'Failed to send fallback r34 photo #{i + 1}: {single_err}')
            finally:
                for _, path, _, _ in chunk:
                    _safe_unlink(path)

        if chunk_idx < total_chunks and R34_ALBUM_DELAY > 0:
            await asyncio.sleep(R34_ALBUM_DELAY)

    return sent_count


async def _send_as_zips(
    message: types.Message,
    downloaded: list[tuple[str, str, str, int]],
    tmpdir: str,
    safe_slug: str,
    tag: str,
    requested_count: int,
    reply_kwargs: dict,
    status: _StatusUpdater,
) -> int:
    """Pack downloaded files into <=R34_ZIP_MAX_BYTES archives on disk and send as documents."""
    total = len(downloaded)
    await status.update(f'18+ Упаковываю {total} артов «{tag}» в ZIP-архив...', force=True)
    parts = await asyncio.to_thread(_build_zip_parts, downloaded, tmpdir, safe_slug, R34_ZIP_MAX_BYTES)
    if not parts:
        return 0

    total_parts = len(parts)
    sent_items = 0
    for part_idx, (zip_path, display_name, item_count, zip_size, part_sources) in enumerate(parts, start=1):
        sources_str = ', '.join(dict.fromkeys(part_sources))
        size_label = _format_mb(zip_size)
        if total_parts == 1:
            count_note = f'{item_count} из {requested_count}' if item_count < requested_count else f'{item_count}'
            await status.update(
                f'18+ Отправляю ZIP-архив «{tag}» ({item_count} артов, {size_label})...',
                force=True,
            )
            caption = f'18+ {tag} — {count_note} артов ({size_label})\nИсточники: {sources_str}'[:1024]
        else:
            await status.update(
                f'18+ Отправляю ZIP {part_idx}/{total_parts} ({item_count} артов, {size_label})...',
                force=True,
            )
            caption = (
                f'18+ {tag} — архив {part_idx}/{total_parts} '
                f'({item_count} артов, {size_label})\nИсточники: {sources_str}'
            )[:1024]

        try:
            await safe_send(
                message.reply_document,
                document=FSInputFile(zip_path, filename=display_name),
                caption=caption,
                **reply_kwargs,
            )
            sent_items += item_count
        except Exception as e:
            logger.warning(f'Failed to send r34 ZIP part {part_idx}/{total_parts}: {e}')
        finally:
            _safe_unlink(zip_path)

        if part_idx < total_parts and R34_ALBUM_DELAY > 0:
            await asyncio.sleep(R34_ALBUM_DELAY)

    return sent_items


@media_router.message(Command('r34'))
async def cmd_r34(message: types.Message):
    reply_kwargs: dict = {}
    if message.chat.is_forum and message.message_thread_id:
        reply_kwargs['message_thread_id'] = message.message_thread_id

    raw_text = message.caption if message.caption else (message.text or '')
    stripped = re.sub(r'^/r34(?:@\w+)?\b', '', raw_text, flags=re.IGNORECASE).strip()

    if not stripped:
        await message.reply(
            'Использование: /r34 <тег> [кол-во] [zip]\n'
            'Примеры:\n'
            '• /r34 hutao 5 — альбом\n'
            f'• /r34 hutao {R34_ZIP_THRESHOLD} — альбомами по {min(R34_ALBUM_SIZE, 10)}\n'
            f'• /r34 hutao 50 — ZIP-архив\n'
            '• /r34 hutao 8 zip — принудительно ZIP\n'
            f'Кол-во: 1–{R34_MAX_COUNT} (по умолчанию 3; свыше {R34_ZIP_THRESHOLD} отправляется ZIP-архивом)',
            **reply_kwargs,
        )
        return

    tag, count, force_zip = _parse_r34_args(raw_text, max_count=R34_MAX_COUNT)
    if not tag:
        await message.reply('Укажи нормальный тег на латинице, например: /r34 hutao 3', **reply_kwargs)
        return

    uid = message.from_user.id if message.from_user else message.chat.id
    if uid in _active_r34_users:
        await message.reply('У тебя уже идёт загрузка /r34 — дождись завершения.', **reply_kwargs)
        return

    now = time.monotonic()
    last_ts = _user_r34_cooldowns.get(uid, 0.0)
    if R34_COOLDOWN_SECONDS > 0 and (now - last_ts) < R34_COOLDOWN_SECONDS:
        wait_left = max(1, int(R34_COOLDOWN_SECONDS - (now - last_ts)))
        await message.reply(f'Не спеши с /r34 — подожди ещё {wait_left} сек.', **reply_kwargs)
        return

    _active_r34_users.add(uid)
    _user_r34_cooldowns[uid] = now

    try:
        wait_msg = await safe_send(message.reply, f'18+ Ищу арты «{tag}» (цель: {count} шт.)...', **reply_kwargs)
        status = _StatusUpdater(wait_msg, min_interval=2.0)

        # Request extra candidates so failed/broken URLs don't short-change the result
        candidate_limit = max(count * 3, 12) if count <= 10 else min(max(count * 2, count + 15), 220)

        async def _on_search_progress(info: dict) -> None:
            stage = info.get('stage')
            found = int(info.get('found') or 0)
            done_src = int(info.get('done_sources') or 0)
            total_src = int(info.get('total_sources') or 4)
            sources_map = info.get('sources') or {}
            active_names = ', '.join(k for k, v in sources_map.items() if v > 0)
            if stage == 'fallback':
                await status.update(
                    f'18+ Поиск «{tag}»: найдено {found} ссылок, добираю на rule34/gelbooru...',
                    force=True,
                )
                return
            suffix = f' ({active_names})' if active_names else ''
            await status.update(
                f'18+ Поиск «{tag}»: найдено {found} ссылок [{done_src}/{total_src}]{suffix}...',
                force=(done_src >= total_src),
            )

        search_timeout = max(R34_TOTAL_TIMEOUT, 45 if count > 20 else R34_TOTAL_TIMEOUT)
        try:
            results = await asyncio.wait_for(
                search_r34(tag, candidate_limit, on_progress=_on_search_progress),
                timeout=search_timeout,
            )
        except asyncio.TimeoutError:
            _user_r34_cooldowns.pop(uid, None)
            await status.update(f'Поиск «{tag}» занял больше {search_timeout} сек. Попробуй ещё раз.', force=True)
            return

        if not results:
            _user_r34_cooldowns.pop(uid, None)
            await status.update(f'18+ Ничего не нашёл по тегу «{tag}». Попробуй другой тег (на латинице).', force=True)
            return

        safe_slug = re.sub(r'[^a-zA-Z0-9_-]+', '_', tag)[:32] or 'art'
        with tempfile.TemporaryDirectory(prefix='r34_') as tmpdir:
            downloaded, _failed = await _download_candidates_to_disk(
                results=results,
                target_count=count,
                tmpdir=tmpdir,
                safe_slug=safe_slug,
                tag=tag,
                status=status,
            )

            if not downloaded:
                _user_r34_cooldowns.pop(uid, None)
                await status.update(
                    f'18+ Найдено {len(results)} ссылок, но не удалось скачать ни одной картинки «{tag}».',
                    force=True,
                )
                return

            use_zip = force_zip or (len(downloaded) > R34_ZIP_THRESHOLD)
            if use_zip:
                sent = await _send_as_zips(
                    message=message,
                    downloaded=downloaded,
                    tmpdir=tmpdir,
                    safe_slug=safe_slug,
                    tag=tag,
                    requested_count=count,
                    reply_kwargs=reply_kwargs,
                    status=status,
                )
            else:
                sent = await _send_as_albums(
                    message=message,
                    downloaded=downloaded,
                    tag=tag,
                    requested_count=count,
                    reply_kwargs=reply_kwargs,
                    status=status,
                )

        if sent > 0:
            await status.delete()
        else:
            await status.update(f'18+ Скачал арты «{tag}», но Telegram не принял отправку.', force=True)
    finally:
        _active_r34_users.discard(uid)
