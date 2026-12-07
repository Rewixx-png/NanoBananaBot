import asyncio
import hmac
import logging
from aiohttp import web

from config import FIGMA_BRIDGE_HOST, FIGMA_BRIDGE_PORT, FIGMA_BRIDGE_SECRET

logger = logging.getLogger(__name__)

_pending: dict[str, dict] = {}
_results: dict[str, str] = {}
_result_events: dict[str, asyncio.Event] = {}


def _is_valid_secret(provided: object) -> bool:
    if not FIGMA_BRIDGE_SECRET or not isinstance(provided, str):
        return False
    return hmac.compare_digest(provided, FIGMA_BRIDGE_SECRET)


async def handle_poll(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({'session_id': None})
    if not _is_valid_secret(data.get('secret')):
        return web.Response(status=403)
    for sid, spec in list(_pending.items()):
        del _pending[sid]
        logger.info(f'figma_bridge: dispatching session {sid} to plugin')
        return web.json_response({'session_id': sid, 'spec': spec})
    return web.json_response({'session_id': None})


async def handle_done(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.Response(status=400)
    if not _is_valid_secret(data.get('secret')):
        return web.Response(status=403)
    sid = data.get('session_id')
    node_id = data.get('node_id', '')
    if sid:
        _results[sid] = node_id
        ev = _result_events.get(sid)
        if ev:
            ev.set()
        logger.info(f'figma_bridge: plugin done session={sid} node_id={node_id}')
    return web.json_response({'ok': True})


async def enqueue_and_wait(session_id: str, spec: dict, timeout: float = 120.0) -> str | None:
    ev = asyncio.Event()
    _result_events[session_id] = ev
    _pending[session_id] = spec
    try:
        await asyncio.wait_for(ev.wait(), timeout=timeout)
        return _results.pop(session_id, None)
    except asyncio.TimeoutError:
        _pending.pop(session_id, None)
        return None
    finally:
        _result_events.pop(session_id, None)


async def start_bridge(host: str = FIGMA_BRIDGE_HOST, port: int = FIGMA_BRIDGE_PORT) -> None:
    app = web.Application()
    app.router.add_post('/figma/poll', handle_poll)
    app.router.add_post('/figma/done', handle_done)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()
    logger.info(f'figma_bridge: listening on {host}:{port}')
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        logger.info('figma_bridge: stopped cleanly')
