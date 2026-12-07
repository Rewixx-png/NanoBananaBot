"""Shared in-memory runtime state with bounded TTL eviction to prevent RAM leaks."""

import time
from typing import Any, Iterator


class TTLDict(dict):
    """dict subclass with lazy TTL expiration and max_size oldest-entry eviction.

    Fully compatible with standard dict operations, isinstance(..., dict), and tests.
    """

    def __init__(self, *, ttl: float = 3600.0, max_size: int = 500):
        super().__init__()
        self._ttl = float(ttl)
        self._max_size = int(max_size)
        self._ts: dict[Any, float] = {}

    def _is_expired(self, key: Any, now: float) -> bool:
        ts = self._ts.get(key)
        return ts is not None and self._ttl > 0 and (now - ts) > self._ttl

    def prune(self) -> int:
        """Remove all expired entries and enforce max_size."""
        now = time.monotonic()
        removed = 0
        if self._ttl > 0:
            expired = [k for k in list(self._ts) if self._is_expired(k, now)]
            for k in expired:
                self._ts.pop(k, None)
                if super().__contains__(k):
                    super().__delitem__(k)
                    removed += 1
        while self._max_size > 0 and len(self) > self._max_size:
            oldest = min(self._ts, key=self._ts.get) if self._ts else next(iter(self))
            self._ts.pop(oldest, None)
            if super().__contains__(oldest):
                super().__delitem__(oldest)
                removed += 1
        return removed

    def __setitem__(self, key: Any, value: Any) -> None:
        now = time.monotonic()
        super().__setitem__(key, value)
        self._ts[key] = now
        if self._max_size > 0 and len(self) > self._max_size:
            self.prune()

    def __getitem__(self, key: Any) -> Any:
        if super().__contains__(key) and self._is_expired(key, time.monotonic()):
            self._ts.pop(key, None)
            super().__delitem__(key)
            raise KeyError(key)
        return super().__getitem__(key)

    def __contains__(self, key: object) -> bool:
        if not super().__contains__(key):
            return False
        if self._is_expired(key, time.monotonic()):
            self._ts.pop(key, None)
            super().__delitem__(key)
            return False
        return True

    def get(self, key: Any, default: Any = None) -> Any:
        if key not in self:
            return default
        return super().__getitem__(key)

    def setdefault(self, key: Any, default: Any = None) -> Any:
        if key not in self:
            self[key] = default
            return default
        return super().__getitem__(key)

    def pop(self, key: Any, *args: Any) -> Any:
        self._ts.pop(key, None)
        return super().pop(key, *args)

    def __delitem__(self, key: Any) -> None:
        self._ts.pop(key, None)
        super().__delitem__(key)

    def clear(self) -> None:
        self._ts.clear()
        super().clear()

    def update(self, *args: Any, **kwargs: Any) -> None:
        items = dict(*args, **kwargs)
        for k, v in items.items():
            self[k] = v

    def __iter__(self) -> Iterator[Any]:
        self.prune()
        return super().__iter__()


# ── Ephemeral request / wizard / cache stores (TTL + bounded size) ────────
pending_image_requests: dict = TTLDict(ttl=3600, max_size=500)
pending_video_requests: dict = TTLDict(ttl=3600, max_size=500)
pending_media_groups: dict = TTLDict(ttl=300, max_size=200)
user_text_cooldowns: dict = TTLDict(ttl=3600, max_size=2000)
user_image_cooldowns: dict = TTLDict(ttl=3600, max_size=2000)
user_video_cooldowns: dict = TTLDict(ttl=3600, max_size=2000)
user_tts_cooldowns: dict = TTLDict(ttl=3600, max_size=2000)
full_access_image_cooldowns: dict = TTLDict(ttl=3600, max_size=2000)
pending_prompt_requests: dict = TTLDict(ttl=3600, max_size=500)
pending_nsfw_configs: dict = TTLDict(ttl=3600, max_size=500)
pending_tts_requests: dict = TTLDict(ttl=3600, max_size=500)
pending_tts_configs: dict = TTLDict(ttl=3600, max_size=500)
pending_suno_configs: dict = TTLDict(ttl=3600, max_size=500)
pending_lyria_configs: dict = TTLDict(ttl=3600, max_size=500)
pending_file_tasks: dict = TTLDict(ttl=3600, max_size=500)
tts_voice_previews: dict = TTLDict(ttl=86400, max_size=500)
generated_draw_messages: dict = TTLDict(ttl=7200, max_size=120)
chat_members_cache: dict = TTLDict(ttl=86400, max_size=500)
dual_histories: dict = TTLDict(ttl=86400, max_size=200)
generated_code_messages: dict = TTLDict(ttl=7200, max_size=60)
chat_context_buffer: dict = TTLDict(ttl=86400, max_size=500)  # chat_id -> list[str]
chat_last_files: dict = TTLDict(ttl=3600, max_size=50)  # chat_id -> {"filename", "data", "ts"}
chat_workspaces: dict = TTLDict(ttl=7200, max_size=200)  # chat_id -> {"path", "ts"}

# ── Persistent / active-runtime stores (DB-backed or live task refs) ──────
paid_unlimited_until: dict = {}
daily_gen_limits: dict = {}
banned_user_ids: set = set()
chat_custom_limits: dict = {}
dual_tasks: dict = {}
running_agent_tasks: dict = {}  # chat_id -> asyncio.Task

_PRUNABLE_STORES: list[TTLDict] = [
    v for v in list(globals().values()) if isinstance(v, TTLDict)
]


def register_ttl_store(store: TTLDict) -> TTLDict:
    """Register an external module TTLDict for periodic background pruning."""
    _PRUNABLE_STORES.append(store)
    return store


def prune_all_state() -> int:
    """Prune expired entries across all registered TTLDict caches."""
    total = 0
    for store in _PRUNABLE_STORES:
        total += store.prune()
    return total
