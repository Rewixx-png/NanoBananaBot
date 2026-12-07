"""R34 / booru art search — fast parallel public booru JSON APIs with Firecrawl fallback."""

import asyncio
from utils import http_session
import io
import logging
import os
import random
import re
from typing import Awaitable, Callable, List, Optional
from urllib.parse import quote

import aiohttp

from config import (
    FIRECRAWL_SCRAPE_URL,
    FIRECRAWL_SEARCH_URL,
    R34_API_TIMEOUT,
    R34_DANBOORU_URL,
    R34_E621_URL,
    R34_KONACHAN_URL,
    R34_SAFEBOORU_URL,
    R34_YANDERE_URL,
)
from services.security_utils import is_safe_url

logger = logging.getLogger(__name__)

_HEADERS = {
    'User-Agent': 'HataniBot/2.0 (Telegram Booru Client)',
}

_BROWSER_IMAGE_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0',
    'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
}

_HOTLINK_REFERER_BY_HOST = (
    ('gelbooru.com', 'https://gelbooru.com/'),
    ('rule34.xxx', 'https://rule34.xxx/'),
)


def _clean_image_url(url: str) -> str:
    """Fix double slashes in booru CDN paths like https://img4.gelbooru.com//samples/..."""
    return re.sub(r'(?<!:)//+', '/', (url or '').strip())


def _download_headers_for_url(url: str) -> dict[str, str]:
    ul = (url or '').lower()
    for host, referer in _HOTLINK_REFERER_BY_HOST:
        if host in ul:
            return {**_BROWSER_IMAGE_HEADERS, 'Referer': referer}
    # Danbooru/Yande.re/Konachan/e621/Safebooru CDNs pass clean bot UA without Cloudflare browser-TLS challenges
    return dict(_HEADERS)

_BOORU_DOMAINS = (
    'gelbooru.com',
    'rule34.xxx',
    'danbooru.donmai.us',
    'konachan.com',
    'yande.re',
    'e621.net',
)

_SKIP_URL_SUBSTRINGS = (
    '/packs/', '/static/', '/assets/', '/avatar', '/icon', '/favicon',
    '/thumbnails/', '/thumbs/', 'logo', 'thumbnail_', '180x180',
    '225x225', '150x150', 'star-child', 'lofter', '/preview/', 'jlist',
)

_STATIC_IMAGE_EXTS = ('.jpg', '.jpeg', '.png', '.webp')


def _is_static_image_url(url: str) -> bool:
    if not url or not url.startswith(('http://', 'https://')):
        return False
    clean = url.split('?', 1)[0].lower()
    if any(s in clean for s in _SKIP_URL_SUBSTRINGS):
        return False
    return clean.endswith(_STATIC_IMAGE_EXTS)


def _normalize_tag_variants(tag: str) -> list[str]:
    """Turn freeform or CamelCase user input like 'Phoenix(ZenlessZoneZero)' into booru tag candidates."""
    raw = re.sub(r'\s+', ' ', (tag or '').strip())
    if not raw:
        return []
    # Split CamelCase ('ZenlessZoneZero' -> 'Zenless_Zone_Zero') and insert '_' before '('
    snake = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', raw)
    snake = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])', '_', snake)
    snake = re.sub(r'(?<=[^_\s])\(', '_(', snake)
    snake = re.sub(r'[\s_]+', '_', snake).strip('_').lower()
    plain_under = raw.lower().replace(' ', '_')
    variants = [snake]
    if plain_under != snake:
        variants.append(plain_under)
    if ' ' in raw:
        variants.append(raw.lower())
    return list(dict.fromkeys(v for v in variants if v))


async def _resolve_danbooru_tags(session: aiohttp.ClientSession, raw_tag: str) -> list[str]:
    """Use Danbooru autocomplete to map casual names like 'hutao' -> 'hu_tao_(genshin_impact)'."""
    q = quote(raw_tag.strip(), safe='')
    url = f'{R34_DANBOORU_URL}/autocomplete.json?search[query]={q}&search[type]=tag_query&limit=5'
    try:
        async with session.get(url, headers=_HEADERS, timeout=aiohttp.ClientTimeout(total=min(6, R34_API_TIMEOUT))) as resp:
            if resp.status == 200:
                data = await resp.json(content_type=None)
                if isinstance(data, list):
                    tags = [str(item.get('value', '')).strip() for item in data if isinstance(item, dict) and item.get('value')]
                    return [t for t in tags if t]
    except Exception as e:
        logger.debug('Danbooru autocomplete failed for %r: %s', raw_tag, e)
    return []


async def _resolve_moebooru_tag(session: aiohttp.ClientSession, base_url: str, candidates: list[str]) -> Optional[str]:
    """Resolve best matching tag on Yande.re / Konachan via /tag.json."""
    for cand in candidates:
        q = quote(cand, safe='')
        url = f'{base_url}/tag.json?name={q}&order=count&limit=5'
        try:
            async with session.get(url, headers=_HEADERS, timeout=aiohttp.ClientTimeout(total=min(6, R34_API_TIMEOUT))) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    if isinstance(data, list) and data:
                        # Prefer exact match, otherwise highest count match
                        for item in data:
                            if isinstance(item, dict) and item.get('name') == cand and int(item.get('count') or 0) > 0:
                                return cand
                        top = max(
                            (i for i in data if isinstance(i, dict) and i.get('name') and int(i.get('count') or 0) > 0),
                            key=lambda i: int(i.get('count') or 0),
                            default=None,
                        )
                        if top:
                            return str(top['name'])
        except Exception:
            continue
    return None


_NSFW_RATINGS = ('e', 'q')


def _with_rating_tag(tag: str, rating_tag: str, max_tags: int = 0) -> str:
    """Append a booru rating filter tag unless caller already specified one or max_tags would be exceeded."""
    if 'rating:' in tag.lower():
        return tag
    parts = tag.split()
    if max_tags and len(parts) >= max_tags:
        return tag
    return f'{tag} {rating_tag}'


async def _search_danbooru(
    session: aiohttp.ClientSession,
    tags: list[str],
    limit: int = 25,
) -> list[tuple[str, str]]:
    explicit: list[tuple[str, str]] = []
    questionable: list[tuple[str, str]] = []
    api_limit = max(25, min(int(limit or 25), 100))
    explicit_stop = max(12, min(api_limit, int(limit or 12)))
    for tag in tags[:2]:
        # Anonymous Danbooru allows up to 2 tags per query: try explicit first, then questionable
        queries = [
            _with_rating_tag(tag, 'rating:e', max_tags=2),
            _with_rating_tag(tag, 'rating:q', max_tags=2),
        ]
        for qtag in dict.fromkeys(queries):
            url = f'{R34_DANBOORU_URL}/posts.json?tags={quote(qtag, safe="_()+-:")}&limit={api_limit}'
            try:
                async with session.get(url, headers=_HEADERS, timeout=aiohttp.ClientTimeout(total=R34_API_TIMEOUT)) as resp:
                    if resp.status != 200:
                        continue
                    posts = await resp.json(content_type=None)
                    if not isinstance(posts, list):
                        continue
                    for post in posts:
                        if not isinstance(post, dict):
                            continue
                        rating = str(post.get('rating') or '').lower()
                        if rating not in _NSFW_RATINGS:
                            continue
                        img_url = _clean_image_url(post.get('large_file_url') or post.get('file_url') or '')
                        if not _is_static_image_url(img_url):
                            continue
                        if rating == 'e':
                            explicit.append(('Danbooru', img_url))
                        else:
                            questionable.append(('Danbooru', img_url))
            except Exception as e:
                logger.debug('Danbooru search failed (%r): %s', qtag, e)
            if len(explicit) >= explicit_stop:
                break
        if explicit or questionable:
            break
    return explicit + questionable


async def _search_moebooru(
    session: aiohttp.ClientSession,
    source: str,
    base_url: str,
    tags: list[str],
    limit: int = 25,
) -> list[tuple[str, str]]:
    explicit: list[tuple[str, str]] = []
    questionable: list[tuple[str, str]] = []
    api_limit = max(25, min(int(limit or 25), 100))
    explicit_stop = max(12, min(api_limit, int(limit or 12)))
    resolved = await _resolve_moebooru_tag(session, base_url, tags)
    query_tags = list(dict.fromkeys(([resolved] if resolved else []) + tags))
    for tag in query_tags[:2]:
        for rating_tag in ('rating:e', 'rating:q'):
            qtag = _with_rating_tag(tag, rating_tag)
            url = f'{base_url}/post.json?tags={quote(qtag, safe="_()+-:")}&limit={api_limit}'
            try:
                async with session.get(url, headers=_HEADERS, timeout=aiohttp.ClientTimeout(total=R34_API_TIMEOUT)) as resp:
                    if resp.status != 200:
                        continue
                    posts = await resp.json(content_type=None)
                    if not isinstance(posts, list):
                        continue
                    for post in posts:
                        if not isinstance(post, dict):
                            continue
                        rating = str(post.get('rating') or '').lower()
                        if rating not in _NSFW_RATINGS:
                            continue
                        img_url = _clean_image_url(post.get('sample_url') or post.get('jpeg_url') or post.get('file_url') or '')
                        if not _is_static_image_url(img_url):
                            continue
                        if rating == 'e':
                            explicit.append((source, img_url))
                        else:
                            questionable.append((source, img_url))
            except Exception as e:
                logger.debug('%s search failed (%r): %s', source, qtag, e)
            if len(explicit) >= explicit_stop:
                break
        if explicit or questionable:
            break
    return explicit + questionable


async def _search_e621(
    session: aiohttp.ClientSession,
    tags: list[str],
    limit: int = 25,
) -> list[tuple[str, str]]:
    explicit: list[tuple[str, str]] = []
    questionable: list[tuple[str, str]] = []
    api_limit = max(25, min(int(limit or 25), 100))
    explicit_stop = max(12, min(api_limit, int(limit or 12)))
    for tag in tags[:2]:
        for rating_tag in ('rating:e', 'rating:q'):
            qtag = _with_rating_tag(tag, rating_tag)
            url = f'{R34_E621_URL}/posts.json?tags={quote(qtag, safe="_()+-:")}&limit={api_limit}'
            try:
                async with session.get(url, headers=_HEADERS, timeout=aiohttp.ClientTimeout(total=R34_API_TIMEOUT)) as resp:
                    if resp.status != 200:
                        continue
                    data = await resp.json(content_type=None)
                    posts = data.get('posts', []) if isinstance(data, dict) else []
                    for post in posts:
                        if not isinstance(post, dict):
                            continue
                        rating = str(post.get('rating') or '').lower()
                        if rating not in _NSFW_RATINGS:
                            continue
                        sample = post.get('sample') or {}
                        file_info = post.get('file') or {}
                        img_url = _clean_image_url(sample.get('url') or file_info.get('url') or '')
                        if not _is_static_image_url(img_url):
                            continue
                        if rating == 'e':
                            explicit.append(('E621', img_url))
                        else:
                            questionable.append(('E621', img_url))
            except Exception as e:
                logger.debug('E621 search failed (%r): %s', qtag, e)
            if len(explicit) >= explicit_stop:
                break
        if explicit or questionable:
            break
    return explicit + questionable


async def _search_safebooru(
    session: aiohttp.ClientSession,
    tags: list[str],
    limit: int = 25,
) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    api_limit = max(25, min(int(limit or 25), 100))
    for tag in tags[:2]:
        url = f'{R34_SAFEBOORU_URL}/index.php?page=dapi&s=post&q=index&json=1&limit={api_limit}&tags={quote(tag, safe="_()+-:")}'
        try:
            async with session.get(url, headers=_HEADERS, timeout=aiohttp.ClientTimeout(total=R34_API_TIMEOUT)) as resp:
                if resp.status != 200:
                    continue
                posts = await resp.json(content_type=None)
                if not isinstance(posts, list):
                    continue
                for post in posts:
                    if not isinstance(post, dict):
                        continue
                    img_url = post.get('sample_url') or post.get('file_url') or ''
                    if _is_static_image_url(img_url):
                        out.append(('Safebooru', img_url))
                if out:
                    break
        except Exception as e:
            logger.debug('Safebooru search failed (%r): %s', tag, e)
    return out


async def _firecrawl_search(session: aiohttp.ClientSession, query: str) -> List[str]:
    """Search via Firecrawl API with key rotation."""
    from keys import load_firecrawl_keys, remove_key
    keys = await load_firecrawl_keys()
    if not keys:
        return []
    payload = {
        'query': query,
        'limit': 10,
        'sources': [{'type': 'web'}],
    }
    for key in keys[:3]:
        try:
            async with session.post(
                FIRECRAWL_SEARCH_URL,
                json=payload,
                headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    raw = data.get('data', [])
                    if isinstance(raw, dict):
                        raw = raw.get('results', []) or raw.get('web', []) or []
                    return [r['url'] for r in raw if isinstance(r, dict) and r.get('url')]
                if resp.status in (401, 402, 429):
                    await remove_key(key, resp.status)
                    continue
                break
        except Exception as e:
            logger.warning(f'Firecrawl search failed ({type(e).__name__}): {e}')
            break
    return []


async def _scrape_page_for_images(session: aiohttp.ClientSession, url: str) -> List[str]:
    """Scrape a booru page for direct image URLs using Firecrawl scrape with key rotation."""
    from keys import load_firecrawl_keys, remove_key
    keys = await load_firecrawl_keys()
    if not keys:
        return []
    for key in keys[:2]:
        try:
            async with session.post(
                FIRECRAWL_SCRAPE_URL,
                json={'url': url, 'formats': ['markdown']},
                headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status in (401, 402, 429):
                    await remove_key(key, resp.status)
                    continue
                if resp.status != 200:
                    return []
                data = await resp.json(content_type=None)
                md = data.get('data', {}).get('markdown', '')
                if not isinstance(md, str):
                    return []
                imgs = re.findall(r'!\[[^\]]*\]\((https?://[^\)]+\.(?:jpg|jpeg|png|webp)[^\)]*)\)', md, re.IGNORECASE)
                imgs += re.findall(r'(https?://[^\s\)]+\.(?:jpg|jpeg|png|webp))', md, re.IGNORECASE)
                good = []
                for u in imgs:
                    u = _clean_image_url(u)
                    if not _is_static_image_url(u):
                        continue
                    ul = u.lower()
                    if any(s in ul for s in ('/images/', '/data/', '/jpeg/', '/image/', '/samples/', '/sample/', '/img/', '/files/')) or re.search(r'/[a-f0-9]{32}/', u):
                        good.append(u)
                return list(dict.fromkeys(good))[:15]
        except Exception:
            return []
    return []


async def _search_firecrawl_fallback(session: aiohttp.ClientSession, tag: str) -> list[tuple[str, str]]:
    """Parallel Firecrawl fallback across gelbooru/rule34 when direct APIs lack results."""
    queries = [f'site:{d} {tag}' for d in ('rule34.xxx', 'gelbooru.com')]
    pages_nested = await asyncio.gather(*(_firecrawl_search(session, q) for q in queries), return_exceptions=True)
    all_page_urls = []
    for item in pages_nested:
        if isinstance(item, list):
            all_page_urls.extend(item)
    if not all_page_urls:
        return []
    random.shuffle(all_page_urls)
    scraped = await asyncio.gather(
        *(_scrape_page_for_images(session, u) for u in all_page_urls[:6]),
        return_exceptions=True,
    )
    found: list[tuple[str, str]] = []
    for img_urls in scraped:
        if not isinstance(img_urls, list):
            continue
        for url in img_urls:
            src = 'Booru'
            for d in _BOORU_DOMAINS:
                if d in url:
                    src = d.split('.')[0].capitalize()
                    break
            found.append((src, url))
    return found


async def search_r34(
    tag: str,
    count: int = 4,
    on_progress: Optional[Callable[[dict], Awaitable[None]]] = None,
) -> List[tuple]:
    """Search booru sites for tagged images using fast parallel direct JSON APIs (+ Firecrawl fallback).

    Returns list of (source_name, image_url) tuples, shuffled and deduplicated.
    Calls optional `on_progress(info)` as each source finishes with live found counts.
    """
    count = max(1, min(count, 250))
    per_source_limit = min(count, 100)
    base_variants = _normalize_tag_variants(tag)
    if not base_variants:
        return []

    async def _emit(payload: dict) -> None:
        if on_progress is None:
            return
        try:
            await on_progress(payload)
        except Exception:
            pass

    all_images: list[tuple[str, str]] = []
    seen: set[str] = set()
    per_source_counts: dict[str, int] = {}

    async with http_session() as session:
        # Resolve friendly tag aliases via Danbooru autocomplete (e.g. 'hutao' -> 'hu_tao_(genshin_impact)')
        resolved_tags = await _resolve_danbooru_tags(session, base_variants[0])
        # Build candidate tag list: put exact normalized tag + top resolved canonical tags
        candidates = list(dict.fromkeys(base_variants + resolved_tags[:3]))
        # Also include stripped parenthetical short tag if resolved e.g. 'hu_tao_(genshin_impact)' -> 'hu_tao'
        for rt in resolved_tags[:2]:
            if '_(' in rt:
                short_tag = rt.split('_(', 1)[0]
                if short_tag and short_tag not in candidates:
                    candidates.append(short_tag)

        # Phase 1: Query NSFW-capable direct booru JSON APIs in parallel (rating:e / rating:q only, no Safebooru)
        source_jobs = [
            ('Yandere', _search_moebooru(session, 'Yandere', R34_YANDERE_URL, candidates, limit=per_source_limit)),
            ('Konachan', _search_moebooru(session, 'Konachan', R34_KONACHAN_URL, candidates, limit=per_source_limit)),
            ('Danbooru', _search_danbooru(session, candidates, limit=per_source_limit)),
            ('E621', _search_e621(session, candidates, limit=per_source_limit)),
        ]

        async def _run_source(name: str, coro) -> tuple[str, list[tuple[str, str]]]:
            try:
                batch = await coro
                return name, batch if isinstance(batch, list) else []
            except Exception:
                return name, []

        tasks = [asyncio.create_task(_run_source(name, coro)) for name, coro in source_jobs]
        total_sources = len(tasks)
        done_sources = 0

        for finished in asyncio.as_completed(tasks):
            src_name, batch = await finished
            done_sources += 1
            added = 0
            for src, url in batch:
                if url not in seen:
                    seen.add(url)
                    all_images.append((src, url))
                    added += 1
            per_source_counts[src_name] = added
            await _emit({
                'stage': 'search',
                'source': src_name,
                'found': len(all_images),
                'done_sources': done_sources,
                'total_sources': total_sources,
                'sources': dict(per_source_counts),
            })

        # Phase 2: Parallel Firecrawl fallback across rule34.xxx & gelbooru.com if direct APIs found fewer than requested
        if len(all_images) < count:
            await _emit({
                'stage': 'fallback',
                'source': 'Firecrawl',
                'found': len(all_images),
                'done_sources': done_sources,
                'total_sources': total_sources,
                'sources': dict(per_source_counts),
            })
            fc_images = await _search_firecrawl_fallback(session, candidates[0])
            fc_added = 0
            for src, url in fc_images:
                if url not in seen:
                    seen.add(url)
                    all_images.append((src, url))
                    fc_added += 1
            if fc_added:
                per_source_counts['Rule34/Gelbooru'] = fc_added
                await _emit({
                    'stage': 'search',
                    'source': 'Rule34/Gelbooru',
                    'found': len(all_images),
                    'done_sources': total_sources,
                    'total_sources': total_sources,
                    'sources': dict(per_source_counts),
                })

    random.shuffle(all_images)
    return all_images[:count]


def _normalize_image_for_telegram(raw_bytes: bytes, max_size: int = 9_500_000) -> Optional[bytes]:
    """Validate and convert downloaded bytes into a Telegram-safe JPEG so IMAGE_PROCESS_FAILED never happens."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.load()
            w, h = img.size
            if w < 64 or h < 64:
                return None
            # Telegram rejects extreme aspect ratios (>20:1)
            if max(w, h) / max(1, min(w, h)) > 15:
                return None
            # Resize oversized images cleanly to <= 2560px on the longest side
            max_side = 2560
            if max(w, h) > max_side:
                img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            if img.mode not in ('RGB',):
                img = img.convert('RGB')
            buf = io.BytesIO()
            img.save(buf, format='JPEG', quality=90, optimize=True)
            data = buf.getvalue()
            if len(data) > max_size:
                buf = io.BytesIO()
                img.save(buf, format='JPEG', quality=78, optimize=True)
                data = buf.getvalue()
            return data if 500 <= len(data) <= max_size else None
    except Exception:
        return None


async def download_image_bytes(
    session: aiohttp.ClientSession,
    url: str,
    max_size: int = 10 * 1024 * 1024,
    max_raw_bytes: int = 25 * 1024 * 1024,
) -> Optional[bytes]:
    """Stream-download and normalize a static image into Telegram-safe JPEG bytes without blowing RAM."""
    url = _clean_image_url(url)
    if not is_safe_url(url) or not _is_static_image_url(url):
        return None
    primary = _download_headers_for_url(url)
    fallback = dict(_HEADERS) if 'Referer' in primary else {**_BROWSER_IMAGE_HEADERS, 'Referer': url}
    for headers in (primary, fallback):
        try:
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status != 200:
                    continue
                ct = (resp.headers.get('Content-Type') or '').lower()
                if ct and 'image' not in ct and 'octet-stream' not in ct:
                    continue
                cl = resp.headers.get('Content-Length')
                if cl and cl.isdigit() and int(cl) > max_raw_bytes:
                    continue
                buf = bytearray()
                too_large = False
                async for chunk in resp.content.iter_chunked(65536):
                    buf.extend(chunk)
                    if len(buf) > max_raw_bytes:
                        too_large = True
                        break
                if too_large or len(buf) < 4000:
                    continue
                raw = bytes(buf)
                del buf
                normalized = await asyncio.to_thread(_normalize_image_for_telegram, raw, min(max_size, 9_500_000))
                del raw
                if normalized:
                    return normalized
        except Exception:
            continue
    return None


def _write_bytes_sync(dest_path: str, data: bytes) -> int:
    with open(dest_path, 'wb') as f:
        f.write(data)
    return len(data)


async def download_image_to_file(
    session: aiohttp.ClientSession,
    url: str,
    dest_path: str,
    max_size: int = 10 * 1024 * 1024,
) -> Optional[int]:
    """Download, normalize, and flush a JPEG image directly to disk to minimize RAM footprint."""
    img_bytes = await download_image_bytes(session, url, max_size=max_size)
    if not img_bytes:
        return None
    try:
        return await asyncio.to_thread(_write_bytes_sync, dest_path, img_bytes)
    except Exception:
        try:
            os.remove(dest_path)
        except OSError:
            pass
        return None
