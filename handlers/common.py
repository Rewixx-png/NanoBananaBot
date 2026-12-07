"""Backward-compatible facade re-exporting modular handler helpers.

Logic is split by domain into:
- handlers.formatting (Markdown/HTML/LaTeX conversion & sanitization)
- handlers.tg_send    (Telegram sending, Rich Messages, progress bars, status callbacks)
- handlers.file_utils (Document/ZIP parsing, code validation, message tracking)
- handlers.fun_media  (Random stickers & GIFs)
- handlers.config_ui  (NSFW/TTS/Image inline configuration screens)
"""

from aiogram import types

from config import MAX_DOCUMENT_UPLOAD_BYTES  # noqa: F401
from handlers.config_ui import (  # noqa: F401
    TTS_VOICES,
    _LYRIA_CFG_DEFAULTS,
    _NSFW_CFG,
    _NSFW_CFG_DEFAULTS,
    _NSFW_CLIP_SKIP,
    _NSFW_DEFAULT_NEG,
    _NSFW_KEYBOARD_LAYOUT,
    _NSFW_PAG,
    _NSFW_RESCALE,
    _NSFW_SCHEDULERS,
    _NSFW_SIZES,
    _NSFW_STEPS,
    _SUNO_CFG_DEFAULTS,
    _TEMP_OPTIONS,
    _TTS_CFG_DEFAULTS,
    _TTS_KEYBOARD_LAYOUT,
    _TTS_LANGS,
    _TTS_TEMPS,
    _cfg_keyboard,
    _nsfw_cfg_keyboard,
    _nsfw_cfg_text,
    _nsfw_default_cfg,
    _prompt_ai_keyboard,
    _providers_keyboard,
    _temp_keyboard,
    _temp_message,
    _tts_cfg_keyboard,
    _tts_cfg_text,
)
from handlers.file_utils import (  # noqa: F401
    SAFE_TEXT_EXTS,
    SAFE_TEXT_MIMES,
    _MAX_TRACKED_CODE_MESSAGES,
    _MAX_TRACKED_DRAW_MESSAGES,
    _code_block_ext,
    _decode_text_payload,
    _extract_text_from_document,
    _extract_zip_contents,
    _fallback_generation_error_explanation,
    _has_kick_execution_signal,
    _is_text_filename,
    _is_text_mime,
    _is_zip_document,
    _looks_binary,
    _project_filename,
    _remember_generated_code_message,
    _remember_generated_draw_message,
    _safe_zip_name,
    _validate_generated_files,
)
from handlers.formatting import (  # noqa: F401
    _HTML_ATTRIBUTES,
    _HTML_PROTOCOLS,
    _REGULAR_HTML_TAGS,
    _RICH_HTML_TAGS,
    _clean_plain_reply,
    _escape_mdv2,
    _md_table_row,
    _md_tables_to_html,
    _md_to_html,
    _sanitize_regular_html,
    _sanitize_rich_html,
    format_telegram_html,
)
from handlers.fun_media import (  # noqa: F401
    _KIRIESHKI_CHAT_ID,
    _KIRIESHKI_STICKER_CACHE_TTL,
    _KIRIESHKI_STICKER_CHANCE,
    _KIRIESHKI_STICKER_SET,
    _PERMA_STICKER_CHANCE,
    _PERMA_STICKER_SET,
    _RANDOM_GIF_CHANCE,
    _RANDOM_MEDIA_MIN_INTERVAL,
    _discover_random_gif_paths,
    _maybe_send_random_chat_media,
    _random_media_last_ts_by_chat,
    _send_kirieshki_sticker,
    _send_perma_sticker,
    _send_random_gif,
    _send_sticker_from_cache,
    _sticker_caches,
)
from handlers.music_ui import (  # noqa: F401
    lyria_cfg_keyboard as _lyria_cfg_keyboard,
    lyria_cfg_text as _lyria_cfg_text,
    suno_quick_keyboard as _suno_quick_keyboard,
    suno_quick_text as _suno_quick_text,
    suno_studio_keyboard as _suno_cfg_keyboard,
    suno_studio_text as _suno_cfg_text,
)
from handlers.tg_send import (  # noqa: F401
    _download_message_photo,
    _track_user,
    edit_or_send,
    make_status_cb,
    reply_formatted,
    reply_kwargs_for_message,
    reply_kwargs_for_thread,
    run_progress_bar,
    safe_send,
    send_rich_message,
)
from utils import check_membership


async def callback_has_access(callback: types.CallbackQuery) -> bool:
    if callback.message is None:
        await callback.answer("Сообщение меню уже недоступно. Открой /start заново.", show_alert=True)
        return False
    allowed = await check_membership(
        callback.message.bot,
        callback.from_user.id,
        callback.message.chat.id,
    )
    if not allowed:
        await callback.answer("Доступ закрыт. Сначала вступи в обязательную беседу.", show_alert=True)
        return False
    return True
