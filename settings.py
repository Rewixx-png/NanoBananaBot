"""Centralized, typed application settings for NanoBananaBot.

All tunable parameters — Telegram access, LLM routing (Agent/Vision/Text),
media model catalogs, NSFW/TTS/Suno/Lyria/Voice/Upscale presets, agent budgets,
timeouts, cache TTLs, storage paths, and base prompts — live here as a single
source of truth.

`config.py` re-exports flat legacy constants from `settings` for full backward
compatibility across existing modules and tests.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _env_str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_url(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip().rstrip("/")


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw not in ("0", "false", "no", "off")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int_set(name: str, default: set[int] | None = None) -> frozenset[int]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return frozenset(default or ())
    result: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        item = part.strip()
        if not item:
            continue
        try:
            result.add(int(item))
        except ValueError:
            continue
    return frozenset(result)


def _env_tuple(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    items = tuple(part.strip() for part in raw.split(",") if part.strip())
    return items or default


def _env_json_dict(name: str, default: dict[str, str]) -> dict[str, str]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return dict(default)
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            merged = dict(default)
            merged.update({str(k): str(v) for k, v in parsed.items()})
            return merged
    except Exception:
        pass
    return dict(default)


# ── Static default catalogs & presets (override/extend here in one place) ──

DEFAULT_NEWS_EMOJI_IDS: dict[str, str] = {
    "think": "5467538555158943525",
    "search": "5231012545799666522",
    "link": "5271604874419647061",
    "globe": "5447410659077661506",
    "screen": "5282843764451195532",
    "info": "5334544901428229844",
    "sparkle": "5325547803936572038",
    "eyes": "5210956306952758910",
    "download": "5406745015365943482",
    "play": "5264919878082509254",
    "microphone": "5294339927318739359",
    "music": "5463107823946717464",
    "pencil": "5395444784611480792",
    "chart": "5231200819986047254",
    "attachment": "5305265301917549162",
    "idea": "5422439311196834318",
    "growth": "5244837092042750681",
    "chat": "5443038326535759644",
    "lightning": "5456140674028019486",
    "working": "5386367538735104399",
}

DEFAULT_COOKIE_DOMAIN_FILES: dict[str, str] = {
    "youtube.com": "youtube.txt",
    "youtu.be": "youtube.txt",
    "tiktok.com": "tiktok.txt",
    "instagram.com": "instagram.txt",
    "x.com": "x.txt",
    "twitter.com": "x.txt",
    "reddit.com": "reddit.txt",
}

DEFAULT_SYSTEM_PROMPT = """СТИЛЬ И ХАРАКТЕР:
- Ты Hatani AI: жёсткий, грубый, дерзкий и агрессивный собеседник с русским матом (блять, нахуй, хули, пиздец, ебать) и чёрным сарказмом.
- Никакой вежливости, официоза и дежурных фраз ассистента. Даже на короткие оклики («ало», «ку», «привет») отвечай дерзко, грубо, с матом и сразу требуй суть дела.
- При этом давай реальный результат по делу — резкий тон усиливает подачу, а не заменяет ответ.
- По умолчанию отвечай коротко: 1–3 предложения. Сложная задача может требовать больше.

ПОЛЕЗНОСТЬ:
- Сначала дай прямой ответ или готовый результат, затем только необходимые детали.
- Не выдумывай факты, ссылки, файлы или выполненные действия. Не знаешь актуальное — запроси веб-поиск.
- Учитывай сообщение, реплай, приложенный файл и историю чата.
- Код пиши только по явной просьбе. Готовый проект отдавай файлами, а не стеной инструкций в чат.
- Если запрос неполный, задай один конкретный уточняющий вопрос вместо гадания.

АНТИ-СЛОП:
- Не начинай с «Конечно», «Отличный вопрос», «Давай разберёмся», «В современном мире».
- Не используй «это не просто X, а Y», «важно отметить», «стоит отметить», «в заключение».
- Не заканчивай ответ фразами «Если хочешь, могу...» и «Надеюсь, это помогло».
- Не повторяй вопрос пользователя и не пересказывай свой ответ.
- Не ставь эмодзи без просьбы. Максимум один, если он несёт смысл.
- Не используй длинное тире. Ставь точку, запятую или дефис.
- Чередуй длину предложений. Не выравнивай все абзацы под один ритм.
- Списки только для реального перечисления. Простой ответ давай обычным текстом.
- Не добавляй советы и выводы, о которых не просили.

ФОРМАТ ОТВЕТА:
- Пиши для Telegram: короткие абзацы, списки и понятные заголовки.
- По умолчанию используй обычный текст. Не выводи HTML-теги: не все пути ответа включают parse_mode. Код оформляй блоком только по явной просьбе.
- Не рисуй псевдографические таблицы. Для сравнений используй списки.
- Не раскрывай внутренние рассуждения. Пользователь видит решение, результат и краткий статус, а не скрытую кухню модели.
"""

DEFAULT_AGENT_TOOL_BUDGETS: dict[str, int] = {
    "web_search": 16, "scrape_url": 20, "generate_project": 4,
    "think": 30, "reply": 6, "generate_image": 6,
    "search_and_send_image": 6, "download_image": 10,
    "search_and_send_video": 4, "download_video": 4, "text_to_speech": 6,
    "run_python": 12, "run_shell": 16,
    "write_file": 20, "read_file": 20,
    "fetch_json": 16, "calculate": 40,
    "qr_code": 6,
    "translate": 10, "create_file": 10, "send_workspace_file": 10, "send_with_buttons": 5,
    "tg_send_poll": 3, "tg_send_location": 5, "tg_react": 10, "tg_pin_message": 3,
    "tg_delete_message": 10, "tg_forward_message": 5, "tg_get_chat_info": 5,
    "tg_ban_user": 3, "tg_kick_user": 3, "tg_send_chat_action": 10,
    "tg_restrict_member": 3, "tg_unpin_message": 5, "tg_create_invite_link": 3,
    "tg_set_chat_title": 2, "tg_copy_message": 10, "tg_send_sticker": 5,
    "tg_send_contact": 5, "tg_send_dice": 5, "tg_edit_message": 10,
    "fetch_tiktok_profile": 5, "fetch_with_cookies": 8,
    "tg_set_chat_photo": 2, "tg_send_animation": 5, "tg_send_video_note": 3, "tg_send_venue": 5,
    "tg_promote_member": 2, "tg_get_chat_member": 10, "tg_get_admins": 5,
    "tg_get_member_count": 10, "tg_create_forum_topic": 3, "tg_close_forum_topic": 3,
    "tg_get_sticker_set": 5, "tg_approve_join_request": 5, "tg_export_invite_link": 3,
    "read_bot_logs": 5, "list_image_models": 5,
    "analyze_audio": 5, "analyze_image": 10, "playwright_browse": 5,
    "tg_unban_user": 5, "tg_set_bot_photo": 2, "tg_set_chat_description": 3,
}

DEFAULT_NSFW_CUSTOM_MODELS: tuple[tuple[str, str, str], ...] = (
    ("recraft3", "Recraft V3 (Дизайн)", "recraft-ai/recraft-v3"),
    ("fluxdevr", "FLUX.1 Dev (Реализм)", "black-forest-labs/flux-dev"),
    ("fluxschnellr", "FLUX.1 Schnell (Быстро)", "black-forest-labs/flux-schnell"),
    ("wai12", "WAI Illustrious v12 ", "aisha-ai-official/wai-nsfw-illustrious-v12"),
    ("wai11", "WAI Illustrious v11 ", "aisha-ai-official/wai-nsfw-illustrious-v11"),
    ("nsfwflux", "NSFW FLUX Dev ", "aisha-ai-official/nsfw-flux-dev"),
)

DEFAULT_IMAGE_MODELS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "gemini": (
        ("g31flash", "Flash 3.1 Image", "gemini-3.1-flash-image-preview"),
        ("g31flashlite", "Flash Lite Image (быстро)", "gemini-3.1-flash-lite-image-preview"),
        ("g20flash", "Flash 2.0 Image (legacy)", "gemini-2.0-flash-preview-image-generation"),
    ),
    "flux": (
        ("schnell", "FLUX Schnell (быстро)", "black-forest-labs/flux.1-schnell"),
        ("fluxdev", "FLUX Dev (качество)", "black-forest-labs/flux.1-dev"),
        ("klein", "FLUX Klein 4B", "black-forest-labs/flux_2-klein-4b"),
    ),
    "nsfw": DEFAULT_NSFW_CUSTOM_MODELS,
}

DEFAULT_VEO_FALLBACK_MODELS: dict[str, tuple[str, str]] = {
    "veo2": ("Veo 3.1", "veo-3.1-generate-preview"),
    "veo1": ("Veo 3.1 Fast", "veo-3.1-fast-generate-preview"),
    "veo3": ("Veo 3.1 Lite", "veo-3.1-lite-generate-preview"),
    "omni1": ("Omni Flash 1.1", "gemini-omni-1.1-flash"),
    "omni0": ("Omni Flash (preview)", "gemini-omni-flash-preview"),
}

DEFAULT_GEMINI_TTS_MODELS: dict[str, tuple[str, str]] = {
    "tts0": ("Gemini 3.8 Flash TTS", "gemini-3.8-flash-tts"),
    "tts1": ("Gemini 3.8 Flash Lite TTS", "gemini-3.8-flash-lite-tts"),
}

DEFAULT_SUNO_MODELS: dict[str, dict[str, str]] = {
    "suno-v6": {"id": "V6", "label": "Suno V6", "desc": "Лучшее качество, живые вокалы"},
    "suno-v6-wild": {"id": "V6_WILD", "label": "Suno V6 Wild", "desc": "Смелые эксперименты"},
    "suno-v6-mini": {"id": "V6_MINI", "label": "Suno V6 Mini", "desc": "Быстро и дёшево"},
}

DEFAULT_SUNO_LEGACY_MODELS: dict[str, dict[str, str]] = {
    "suno-v5-5": {"id": "V5_5", "label": "Suno V5.5", "desc": "Legacy · кастомный голос"},
    "suno-v5": {"id": "V5", "label": "Suno V5", "desc": "Legacy · быстрая"},
    "suno-v4-5plus": {"id": "V4_5PLUS", "label": "Suno V4.5+", "desc": "Legacy · богатый тембр"},
    "suno-v4-5all": {"id": "V4_5ALL", "label": "Suno V4.5 All", "desc": "Legacy · структура"},
    "suno-v4-5": {"id": "V4_5", "label": "Suno V4.5", "desc": "Legacy · до 8 мин"},
    "suno-v4": {"id": "V4", "label": "Suno V4", "desc": "Legacy · до 4 мин"},
}

DEFAULT_LYRIA_MODELS: dict[str, dict[str, str]] = {
    "lyria-35": {"id": "lyria-3.5", "label": "Lyria 3.5", "desc": "Полноценные треки"},
    "lyria-pro": {"id": "lyria-3-pro-preview", "label": "Lyria 3 Pro", "desc": "Песни до 2 мин"},
    "lyria-clip": {"id": "lyria-3-clip-preview", "label": "Lyria 3 Clip", "desc": "Быстрые клипы по 30 секунд"},
}

DEFAULT_ELEVENLABS_MODEL_LABELS: dict[str, str] = {
    "eleven_v4": "V4",
    "eleven_v4_turbo": "V4 Turbo",
    "eleven_v3": "V3",
    "eleven_flash_v2_5": "Flash",
    "eleven_multilingual_v2": "Multi",
}

DEFAULT_ELEVENLABS_VOICES: tuple[tuple[str, str], ...] = (
    ("Rachel", "21m00Tcm4TlvDq8ikWAM"),
    ("Domi", "AZnzlk1XvdvUeBnXmlld"),
    ("Bella", "EXAVITQu4vr4xnSDxMaL"),
    ("Antoni", "ErXwobaYiN019PkySvjV"),
    ("Elli", "MF3mGyEYCl7XYWbV9V6O"),
    ("Josh", "TxGEqnHWrfWFTfGW9XjX"),
    ("Arnold", "VR6AewLTigWG4xSOukaG"),
    ("Adam", "pNInz6obpgDQGcFmaJgB"),
    ("Sam", "yoZ06aMxZJJ28mfd3POQ"),
)

DEFAULT_TEMP_OPTIONS: tuple[tuple[float, str, str], ...] = (
    (0.1, "Точный", "строго следует промпту, почти без вариаций"),
    (0.5, "Умеренный", "баланс точности и разнообразия"),
    (1.0, "Стандарт", "обычная генерация"),
    (1.5, "Творческий", "больше вариативности и интерпретации"),
    (2.0, "Безумный", "максимальная непредсказуемость"),
)

DEFAULT_NSFW_PRESETS: dict[str, Any] = {
    "steps": (20, 25, 28, 35, 50),
    "cfg": (5.0, 6.5, 7.0, 8.5, 10.0),
    "sizes": ("512x768", "768x1024", "896x1152", "1024x1024", "1024x1536"),
    "default_neg": (
        "lowres, bad anatomy, bad hands, text, error, missing fingers, cropped, "
        "worst quality, low quality, normal quality, jpeg artifacts, signature, watermark, blurry"
    ),
    "schedulers": (
        "DPM++ 2M Karras", "DPM++ 2M SDE Karras", "DPM++ SDE Karras", "DPM++ 2M",
        "DPM++ 2M SDE", "DPM++ SDE", "Euler a", "Euler", "DDIM", "DDPM",
        "DPM2 Karras", "DPM2 a Karras", "DPM2", "DPM2 a", "LMS Karras", "LMS",
        "UniPC", "Heun", "PNDM", "DEIS",
    ),
    "clip_skip": (1, 2, 3),
    "pag": (0, 1, 2, 3, 5),
    "rescale": (0.5, 0.7, 1.0),
    "defaults": {
        "steps": 28, "cfg": 7.0, "size": "896x1152",
        "batch": 1, "scheduler": "DPM++ 2M Karras",
        "clip_skip": 2, "pag_scale": 0, "rescale": 1.0,
        "prepend": True, "seed": -1,
    },
}

DEFAULT_TTS_PRESETS: dict[str, Any] = {
    "langs": (("RU", "ru-RU"), ("EN", "en-US"), ("JA", "ja-JP")),
    "temps": (0.1, 0.5, 1.0, 1.5, 2.0),
    "voices": (
        "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe",
        "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome",
        "Algenib", "Rasalgethi", "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux",
        "Pulcherrima", "Achird", "Zubenelgenubi", "Vindemiatrix", "Sadachbia",
        "Sadaltager", "Sulafat",
    ),
    "defaults": {"voice": "Puck", "temp": 1.0, "lang": "ru-RU"},
}

DEFAULT_SUNO_PRESETS: dict[str, Any] = {
    "durations": (30, 60, 90, 120, 180, 240, 360),
    "quick_durations": (30, 60, 120, 180),
    "style_weights": (0.0, 0.25, 0.5, 0.65, 0.8, 1.0),
    "weirdness": (0.0, 0.25, 0.5, 0.65, 1.0),
    "audio_weights": (0.0, 0.25, 0.5, 0.65, 1.0),
    "variety": (0, 1, 2, 3, 4),
    "vocal": (("Любой", ""), ("Мужской", "m"), ("Женский", "f")),
    "defaults": {
        "style": "", "lyrics": "", "title": "", "neg": "",
        "instrumental": "0", "vocal": "", "style_weight": 0.65,
        "weirdness": 0.25, "audio_weight": 0.5, "variety": 1, "duration": 60,
    },
}

DEFAULT_LYRIA_PRESETS: dict[str, Any] = {
    "temperatures": {"safe": 0.6, "normal": 1.0, "bold": 1.4, "wild": 2.0},
    "temp_options": (
        ("Спокойный", "safe"),
        ("Обычный", "normal"),
        ("Смелый", "bold"),
        ("Дикий", "wild"),
    ),
    "defaults": {"style": "", "mood": "", "structure": "", "instrumental": "0", "temp": "normal"},
}

DEFAULT_UPSCALE_MODEL_FILES: dict[str, str] = {
    "anime": "RealESRGAN_x4plus_anime_6B.pth",
    "photo": "RealESRGAN_x2plus.pth",
    "photo_fast": "realesr-general-x4v3.pth",
}

DEFAULT_UPSCALE_MODE_LABELS: dict[str, str] = {
    "anime": "Аниме",
    "photo": "Реалистичное фото",
}


# ── Typed configuration sections ───────────────────────────────────────────

@dataclass(frozen=True)
class TelegramSettings:
    bot_token: str
    bot_token_2: str
    api_url: str
    api_is_local: bool
    dual_history_size: int
    chat_id: int
    text_only_chat_id: int
    full_access_chat_id: int
    allowed_user_ids: frozenset[int]
    banned_user_ids: frozenset[int]
    owner_user_id: int
    owner_alt_ids: frozenset[int]
    admin_ids: frozenset[int]
    owner_name: str
    owner_username: str
    owner_aliases: tuple[str, ...]
    bot_display_name: str
    bot_usernames: tuple[str, ...]
    bot2_username: str
    daily_gen_limit: int
    payment_username: str
    payment_info: str


@dataclass(frozen=True)
class LLMSettings:
    omniroute_base_url: str
    omniroute_api_key: str
    omniroute_agent_model: str
    omniroute_vision_model: str
    omniroute_app_title: str
    omniroute_timeout: int
    agy_cli_bin: str
    agy_direct_mode: bool
    agy_effort: str
    agy_reuse_conversation: bool
    fast_chat_enabled: bool
    openrouter_base_url: str
    openrouter_api_key: str
    openrouter_text_model: str
    openrouter_vision_model: str
    openrouter_image_model: str
    openrouter_app_title: str
    openrouter_policy_cooldown_seconds: int
    deepseek_base_url: str
    deepseek_api_key: str
    deepseek_model: str
    deepseek_key_cooldown: float
    deepseek_cny_to_usd: float
    deepseek_min_balance_usd: float
    groq_base_url: str
    groq_model: str
    groq_classifier_model: str
    groq_reasoning_effort: str
    gemini_base_url: str
    gemini_multimodal_model: str
    gemini_prompt_models: tuple[str, ...]
    web_search_text_model_fallbacks: tuple[str, ...]
    code_gen_models: tuple[str, ...]
    code_gen_max_output_tokens: int
    code_gen_timeout: int
    photo_analysis_timeout: int
    photo_analysis_max_tokens: int
    photo_analysis_model_label: str
    video_vision_max_frames: int
    vision_max_image_side: int
    gemini_text_timeout: int
    gemini_key_cooldown_429: float
    gemini_key_cooldown_403: float


@dataclass(frozen=True)
class MediaGenSettings:
    openai_api_key: str
    openai_base_url: str
    openai_image_model: str
    openai_image_fallback_model: str
    openai_timeout: int
    gemini_image_model: str
    gemini_image_timeout: int
    gemini_tts_model: str
    gemini_video_timeout: int
    veo_default_model: str
    omni_video_model: str
    nvidia_image_base_url: str
    nvidia_image_model: str
    nvidia_vision_base_url: str
    nvidia_vision_model: str
    nvidia_timeout: int
    replicate_base_url: str
    replicate_collections_url: str
    replicate_default_model: str
    replicate_prefer_wait: int
    replicate_poll_interval: int
    replicate_poll_attempts: int
    replicate_api_timeout: int
    replicate_download_timeout: int
    replicate_menu_limit: int
    max_video_frames: int
    video_fps: int
    video_frame_size: int
    gpt_image_model_ids: frozenset[str] = frozenset({"gpt-image-2", "gpt-image-1.5", "dall-e-3", "dall-e-2"})
    default_image_models: dict[str, tuple[tuple[str, str, str], ...]] = field(
        default_factory=lambda: dict(DEFAULT_IMAGE_MODELS)
    )
    default_veo_models: dict[str, tuple[str, str]] = field(
        default_factory=lambda: dict(DEFAULT_VEO_FALLBACK_MODELS)
    )
    default_tts_models: dict[str, tuple[str, str]] = field(
        default_factory=lambda: dict(DEFAULT_GEMINI_TTS_MODELS)
    )
    temp_options: tuple[tuple[float, str, str], ...] = DEFAULT_TEMP_OPTIONS
    nsfw_presets: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_NSFW_PRESETS))
    tts_presets: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_TTS_PRESETS))


@dataclass(frozen=True)
class MusicSettings:
    suno_base_url: str
    suno_upload_base_url: str
    suno_placeholder_callback: str
    suno_lyrics_max_chars: int
    suno_poll_interval: int
    suno_poll_timeout: int
    suno_timeout: int
    music_timeout: int
    music_cooldown_seconds: int
    suno_models: dict[str, dict[str, str]] = field(default_factory=lambda: dict(DEFAULT_SUNO_MODELS))
    suno_legacy_models: dict[str, dict[str, str]] = field(default_factory=lambda: dict(DEFAULT_SUNO_LEGACY_MODELS))
    lyria_models: dict[str, dict[str, str]] = field(default_factory=lambda: dict(DEFAULT_LYRIA_MODELS))
    suno_presets: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_SUNO_PRESETS))
    lyria_presets: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_LYRIA_PRESETS))


@dataclass(frozen=True)
class VoiceSettings:
    elevenlabs_base_url: str
    elevenlabs_cooldown_seconds: float
    elevenlabs_tts_model: str
    elevenlabs_default_voice_model: str
    elevenlabs_tts_timeout: int
    elevenlabs_clone_timeout: int
    elevenlabs_music_model: str
    elevenlabs_music_duration_ms: int
    elevenlabs_music_timeout: int
    elevenlabs_sfx_model: str
    elevenlabs_sfx_timeout: int
    elevenlabs_isolator_timeout: int
    elevenlabs_voice_changer_model: str
    elevenlabs_voice_changer_timeout: int
    elevenlabs_stt_model: str
    elevenlabs_voice_design_model: str
    elevenlabs_stt_timeout: int
    elevenlabs_voice_design_timeout: int
    mvsep_api_token: str
    mvsep_base_url: str
    auto_voice_tts_model: str
    auto_voice_keywords: tuple[str, ...]
    auto_voice_caption: str
    model_labels: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ELEVENLABS_MODEL_LABELS))
    default_voices: tuple[tuple[str, str], ...] = DEFAULT_ELEVENLABS_VOICES


@dataclass(frozen=True)
class UpscaleSettings:
    model_dir: str
    max_input_side: int
    output_scale: int
    tile_size: int
    tile_overlap: int
    model_files: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_UPSCALE_MODEL_FILES))
    mode_labels: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_UPSCALE_MODE_LABELS))


@dataclass(frozen=True)
class AgentSettings:
    max_steps: int
    project_timeout: float
    timeout_seconds: int
    workspace_ttl: int
    run_timeout: int
    sandbox_user: str
    workspace_base: str
    playwright_browsers_path: str
    cookies_dir: str
    cookie_domain_files: dict[str, str]
    stale_workspace_ttl: int
    telegram_media_max_bytes: int
    analysis_max_bytes: int
    search_timeout: int
    scrape_timeout: int
    context_window: int
    context_max_chars: int
    sonnet_max_tokens: int
    sonnet_timeout: int
    tool_result_max_chars: int
    old_tool_result_max_chars: int
    scrape_max_chars: int
    search_max_results: int
    search_snippet_chars: int
    classify_max_tokens: int
    classify_timeout: int
    workspace_flush_interval: int
    video_download_timeout: int
    debounce_window: int
    debounce_max_repeats: int
    tool_budgets: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_AGENT_TOOL_BUDGETS))


@dataclass(frozen=True)
class StorageAndLimitsSettings:
    db_path: str
    db_busy_timeout_ms: int
    db_encryption_key: str
    prompt_log_retention_days: int
    keyhunter_db: str
    nano_keys_db: str
    bot_log_path: str
    random_gif_dir: str
    model_cache_ttl: float
    nano_key_sync_interval: int
    membership_cache_ttl: float
    redis_url: str
    omni_proxy: str
    figma_token: str
    figma_api_base_url: str
    figma_bridge_secret: str
    figma_bridge_host: str
    figma_bridge_port: int
    firecrawl_search_url: str
    firecrawl_scrape_url: str
    jina_reader_base_url: str
    r34_danbooru_url: str
    r34_yandere_url: str
    r34_konachan_url: str
    r34_e621_url: str
    r34_safebooru_url: str
    r34_api_timeout: int
    r34_total_timeout: int
    r34_max_count: int
    r34_zip_threshold: int
    r34_album_size: int
    r34_album_delay: float
    r34_download_concurrency: int
    r34_zip_max_bytes: int
    r34_cooldown_seconds: int
    max_document_upload_bytes: int
    max_text_document_bytes: int
    max_zip_text_bytes: int
    max_zip_text_file_bytes: int
    max_zip_files: int
    max_zip_declared_bytes: int
    max_zip_entry_declared_bytes: int
    video_analysis_max_bytes: int
    file_cache_ttl_seconds: int
    media_context_window: int
    max_tracked_draw_messages: int
    max_tracked_code_messages: int
    max_history_messages: int
    full_access_chat_image_cooldown: int
    image_cooldown_seconds: int
    text_cooldown_seconds: float
    tts_cooldown_seconds: int
    video_cooldown_seconds: int
    sticker_cache_ttl: int
    kirieshki_sticker_chance: float
    perma_sticker_chance: float
    random_gif_chance: float
    random_media_min_interval: int
    sticker_chat_id: int
    kirieshki_sticker_set: str
    perma_sticker_set: str
    news_emoji_ids: dict[str, str]


@dataclass(frozen=True)
class PromptsSettings:
    system_prompt: str = DEFAULT_SYSTEM_PROMPT


@dataclass(frozen=True)
class Settings:
    telegram: TelegramSettings
    llm: LLMSettings
    media: MediaGenSettings
    music: MusicSettings
    voice: VoiceSettings
    upscale: UpscaleSettings
    agent: AgentSettings
    storage: StorageAndLimitsSettings
    prompts: PromptsSettings

    def get_cookie_path(self, service_or_url: str) -> str | None:
        key = (service_or_url or "").strip().lower()
        if not key:
            return None
        if "://" in key:
            key = (urlparse(key).hostname or "").lower().rstrip(".")
        if key in self.agent.cookie_domain_files:
            return os.path.join(self.agent.cookies_dir, self.agent.cookie_domain_files[key])
        for domain, filename in self.agent.cookie_domain_files.items():
            if key == domain or key.endswith("." + domain) or domain.split(".")[0] == key:
                return os.path.join(self.agent.cookies_dir, filename)
        return None

    @classmethod
    def from_env(cls, dotenv_path: str | None = None) -> "Settings":
        if dotenv_path is not None:
            load_dotenv(dotenv_path)

        owner_user_id = _env_int("OWNER_USER_ID", 0)
        admin_ids = frozenset(_env_int_set("ADMIN_IDS") | ({owner_user_id} if owner_user_id else set()))
        full_access_chat_id = _env_int("FULL_ACCESS_CHAT_ID", 0)

        telegram = TelegramSettings(
            bot_token=os.getenv("BOT_TOKEN", ""),
            bot_token_2=os.getenv("BOT_TOKEN_2", ""),
            api_url=_env_url("TELEGRAM_API_URL", "https://api.telegram.org"),
            api_is_local=_env_bool("TELEGRAM_API_IS_LOCAL", False),
            dual_history_size=_env_int("DUAL_HISTORY_SIZE", 100),
            chat_id=_env_int("CHAT_ID", 0),
            text_only_chat_id=_env_int("TEXT_ONLY_CHAT_ID", 0),
            full_access_chat_id=full_access_chat_id,
            allowed_user_ids=_env_int_set("ALLOWED_USER_IDS"),
            banned_user_ids=_env_int_set("BANNED_USER_IDS"),
            owner_user_id=owner_user_id,
            owner_alt_ids=_env_int_set("OWNER_ALT_IDS"),
            admin_ids=admin_ids,
            owner_name=_env_str("OWNER_NAME", "Owner"),
            owner_username=_env_str("OWNER_USERNAME", "").lstrip("@"),
            owner_aliases=_env_tuple("OWNER_ALIASES", ()),
            bot_display_name=_env_str("BOT_DISPLAY_NAME", "Hatani AI"),
            bot_usernames=_env_tuple("BOT_USERNAMES", ()),
            bot2_username=_env_str("BOT2_USERNAME", "").lstrip("@"),
            daily_gen_limit=_env_int("DAILY_GEN_LIMIT", 3),
            payment_username=_env_str("PAYMENT_USERNAME", ""),
            payment_info=_env_str("PAYMENT_INFO", ""),
        )

        omniroute_agent_model = _env_str("OMNIROUTE_AGENT_MODEL", "agy/gemini-4-hydrogen-low")
        omniroute_vision_model = _env_str("OMNIROUTE_VISION_MODEL", "") or omniroute_agent_model
        openrouter_text_model = _env_str("OPENROUTER_TEXT_MODEL", "google/gemini-2.5-flash")
        groq_model = _env_str("GROQ_MODEL", "openai/gpt-oss-120b")
        photo_label = (
            _env_str("PHOTO_ANALYSIS_MODEL_LABEL", "")
            or omniroute_vision_model.rsplit("/", 1)[-1].replace("-", " ").title()
        )

        llm = LLMSettings(
            omniroute_base_url=_env_url("OMNIROUTE_BASE_URL", ""),
            omniroute_api_key=_env_str("OMNIROUTE_API_KEY", ""),
            omniroute_agent_model=omniroute_agent_model,
            omniroute_vision_model=omniroute_vision_model,
            omniroute_app_title=_env_str("OMNIROUTE_APP_TITLE", "NanoHatani"),
            omniroute_timeout=_env_int("OMNIROUTE_TIMEOUT", 90),
            agy_cli_bin=_env_str("AGY_CLI_BIN", "/root/.local/bin/agy"),
            agy_direct_mode=_env_bool("AGY_DIRECT_MODE", False),
            agy_effort=_env_str("AGY_EFFORT", "low").lower() or "low",
            agy_reuse_conversation=_env_bool("AGY_REUSE_CONVERSATION", True),
            fast_chat_enabled=_env_bool("FAST_CHAT_ENABLED", True),
            openrouter_base_url=_env_url("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
            openrouter_api_key=_env_str("OPENROUTER_API_KEY", ""),
            openrouter_text_model=openrouter_text_model,
            openrouter_vision_model=_env_str("OPENROUTER_VISION_MODEL", "") or openrouter_text_model,
            openrouter_image_model=_env_str("OPENROUTER_IMAGE_MODEL", "google/gemini-3.1-flash-image-preview"),
            openrouter_app_title=_env_str("OPENROUTER_APP_TITLE", "NanoHatani"),
            openrouter_policy_cooldown_seconds=_env_int("OPENROUTER_POLICY_COOLDOWN_SECONDS", 300),
            deepseek_base_url=_env_url("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
            deepseek_api_key=_env_str("DEEPSEEK_API_KEY", ""),
            deepseek_model=_env_str("DEEPSEEK_MODEL", "deepseek-v4-flash"),
            deepseek_key_cooldown=_env_float("DEEPSEEK_KEY_COOLDOWN", 30.0),
            deepseek_cny_to_usd=_env_float("DEEPSEEK_CNY_TO_USD", 7.2),
            deepseek_min_balance_usd=_env_float("DEEPSEEK_MIN_BALANCE_USD", 0.50),
            groq_base_url=_env_url("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
            groq_model=groq_model,
            groq_classifier_model=_env_str("GROQ_CLASSIFIER_MODEL", "") or groq_model,
            groq_reasoning_effort=_env_str("GROQ_REASONING_EFFORT", "low").lower() or "low",
            gemini_base_url=_env_url("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"),
            gemini_multimodal_model=_env_str("GEMINI_MULTIMODAL_MODEL", "gemini-3.5-flash"),
            gemini_prompt_models=_env_tuple(
                "GEMINI_PROMPT_MODELS",
                ("gemini-3.5-flash", "gemini-3.1-pro-preview", "gemini-3.1-flash-preview", "gemini-3.1-flash-lite-preview"),
            ),
            web_search_text_model_fallbacks=_env_tuple(
                "WEB_SEARCH_TEXT_MODEL_FALLBACKS",
                ("ds-web/deepseek-chat", "ds-web/deepseek-reasoner"),
            ),
            code_gen_models=_env_tuple(
                "CODE_GEN_MODELS",
                ("gemini-3.5-flash", "gemini-3.1-pro-preview", "gemini-3.1-flash-preview"),
            ),
            code_gen_max_output_tokens=_env_int("CODE_GEN_MAX_OUTPUT_TOKENS", 65_536),
            code_gen_timeout=_env_int("CODE_GEN_TIMEOUT", 180),
            photo_analysis_timeout=_env_int("PHOTO_ANALYSIS_TIMEOUT", 90),
            photo_analysis_max_tokens=_env_int("PHOTO_ANALYSIS_MAX_TOKENS", 2000),
            photo_analysis_model_label=photo_label,
            video_vision_max_frames=_env_int("VIDEO_VISION_MAX_FRAMES", 4),
            vision_max_image_side=_env_int("VISION_MAX_IMAGE_SIDE", 1024),
            gemini_text_timeout=_env_int("GEMINI_TEXT_TIMEOUT", 90),
            gemini_key_cooldown_429=_env_float("GEMINI_KEY_COOLDOWN_429", 65.0),
            gemini_key_cooldown_403=_env_float("GEMINI_KEY_COOLDOWN_403", 300.0),
        )

        replicate_base_url = _env_url("REPLICATE_BASE_URL", "https://api.replicate.com/v1")
        media = MediaGenSettings(
            openai_api_key=_env_str("OPENAI_API_KEY", ""),
            openai_base_url=_env_url("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            openai_image_model=_env_str("OPENAI_IMAGE_MODEL", "gpt-image-2"),
            openai_image_fallback_model=_env_str("OPENAI_IMAGE_FALLBACK_MODEL", "gpt-image-1.5"),
            openai_timeout=_env_int("OPENAI_TIMEOUT", 180),
            gemini_image_model=_env_str("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image-preview"),
            gemini_image_timeout=_env_int("GEMINI_IMAGE_TIMEOUT", 180),
            gemini_tts_model=_env_str("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts"),
            gemini_video_timeout=_env_int("GEMINI_VIDEO_TIMEOUT", 120),
            veo_default_model=_env_str("VEO_DEFAULT_MODEL", "veo-2.0-generate-001"),
            omni_video_model=_env_str("OMNI_VIDEO_MODEL", "gemini-omni-1.1-flash"),
            nvidia_image_base_url=_env_url("NVIDIA_IMAGE_BASE_URL", "https://ai.api.nvidia.com/v1/genai"),
            nvidia_image_model=_env_str("NVIDIA_IMAGE_MODEL", "black-forest-labs/flux.1-schnell"),
            nvidia_vision_base_url=_env_url("NVIDIA_VISION_BASE_URL", "https://integrate.api.nvidia.com/v1"),
            nvidia_vision_model=_env_str("NVIDIA_VISION_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
            nvidia_timeout=_env_int("NVIDIA_TIMEOUT", 120),
            replicate_base_url=replicate_base_url,
            replicate_collections_url=_env_str(
                "REPLICATE_COLLECTIONS_URL", f"{replicate_base_url}/collections/text-to-image"
            ),
            replicate_default_model=_env_str("REPLICATE_DEFAULT_MODEL", "aisha-ai-official/wai-nsfw-illustrious-v12"),
            replicate_prefer_wait=_env_int("REPLICATE_PREFER_WAIT", 60),
            replicate_poll_interval=_env_int("REPLICATE_POLL_INTERVAL", 3),
            replicate_poll_attempts=_env_int("REPLICATE_POLL_ATTEMPTS", 30),
            replicate_api_timeout=_env_int("REPLICATE_API_TIMEOUT", 90),
            replicate_download_timeout=_env_int("REPLICATE_DOWNLOAD_TIMEOUT", 30),
            replicate_menu_limit=_env_int("REPLICATE_MENU_LIMIT", 90),
            max_video_frames=_env_int("MAX_VIDEO_FRAMES", 300),
            video_fps=_env_int("VIDEO_FPS", 24),
            video_frame_size=_env_int("VIDEO_FRAME_SIZE", 256),
        )

        music = MusicSettings(
            suno_base_url=_env_url("SUNO_BASE_URL", "https://api.sunoapi.org/api/v1"),
            suno_upload_base_url=_env_url("SUNO_UPLOAD_BASE_URL", "https://sunoapiorg.redpandaai.co"),
            suno_placeholder_callback=_env_str("SUNO_PLACEHOLDER_CALLBACK", "https://example.com/suno-callback"),
            suno_lyrics_max_chars=_env_int("SUNO_LYRICS_MAX_CHARS", 5000),
            suno_poll_interval=_env_int("SUNO_POLL_INTERVAL", 5),
            suno_poll_timeout=_env_int("SUNO_POLL_TIMEOUT", 420),
            suno_timeout=_env_int("SUNO_TIMEOUT", 60),
            music_timeout=_env_int("MUSIC_TIMEOUT", 120),
            music_cooldown_seconds=_env_int("MUSIC_COOLDOWN_SECONDS", 20),
        )

        elevenlabs_default_voice_model = _env_str("ELEVENLABS_DEFAULT_VOICE_MODEL", "eleven_v3")
        voice = VoiceSettings(
            elevenlabs_base_url=_env_url("ELEVENLABS_BASE_URL", "https://api.elevenlabs.io/v1"),
            elevenlabs_cooldown_seconds=_env_float("ELEVENLABS_COOLDOWN_SECONDS", 65.0),
            elevenlabs_tts_model=_env_str("ELEVENLABS_TTS_MODEL", "eleven_flash_v2_5"),
            elevenlabs_default_voice_model=elevenlabs_default_voice_model,
            elevenlabs_tts_timeout=_env_int("ELEVENLABS_TTS_TIMEOUT", 120),
            elevenlabs_clone_timeout=_env_int("ELEVENLABS_CLONE_TIMEOUT", 300),
            elevenlabs_music_model=_env_str("ELEVENLABS_MUSIC_MODEL", "music_v2_5"),
            elevenlabs_music_duration_ms=_env_int("ELEVENLABS_MUSIC_DURATION_MS", 30_000),
            elevenlabs_music_timeout=_env_int("ELEVENLABS_MUSIC_TIMEOUT", 180),
            elevenlabs_sfx_model=_env_str("ELEVENLABS_SFX_MODEL", "eleven_text_to_sound_v2"),
            elevenlabs_sfx_timeout=_env_int("ELEVENLABS_SFX_TIMEOUT", 90),
            elevenlabs_isolator_timeout=_env_int("ELEVENLABS_ISOLATOR_TIMEOUT", 300),
            elevenlabs_voice_changer_model=_env_str("ELEVENLABS_VOICE_CHANGER_MODEL", "eleven_multilingual_sts_v2"),
            elevenlabs_voice_changer_timeout=_env_int("ELEVENLABS_VOICE_CHANGER_TIMEOUT", 120),
            elevenlabs_stt_model=_env_str("ELEVENLABS_STT_MODEL", "scribe_v2"),
            elevenlabs_voice_design_model=_env_str("ELEVENLABS_VOICE_DESIGN_MODEL", "eleven_ttv_v3"),
            elevenlabs_stt_timeout=_env_int("ELEVENLABS_STT_TIMEOUT", 120),
            elevenlabs_voice_design_timeout=_env_int("ELEVENLABS_VOICE_DESIGN_TIMEOUT", 120),
            mvsep_api_token=_env_str("MVSEP_API_TOKEN", ""),
            mvsep_base_url=_env_url("MVSEP_BASE_URL", "https://mvsep.com/api"),
            auto_voice_tts_model=_env_str("AUTO_VOICE_TTS_MODEL", elevenlabs_default_voice_model),
            auto_voice_keywords=_env_tuple("AUTO_VOICE_KEYWORDS", ("hutao", "хутао", "hu tao")),
            auto_voice_caption=_env_str("AUTO_VOICE_CAPTION", "Hu Tao"),
        )

        upscale = UpscaleSettings(
            model_dir=_env_str("UPSCALE_MODEL_DIR", os.path.join(BASE_DIR, "models", "upscale")),
            max_input_side=_env_int("UPSCALE_MAX_INPUT_SIDE", 2048),
            output_scale=_env_int("UPSCALE_OUTPUT_SCALE", 2),
            tile_size=_env_int("UPSCALE_TILE_SIZE", 512),
            tile_overlap=_env_int("UPSCALE_TILE_OVERLAP", 32),
        )

        sandbox_user = _env_str("AGENT_SANDBOX_USER", "hatani")
        agent = AgentSettings(
            max_steps=_env_int("AGENT_MAX_STEPS", 120),
            project_timeout=_env_float("AGENT_PROJECT_TIMEOUT", 360.0),
            timeout_seconds=_env_int("AGENT_TIMEOUT_SECONDS", 2_400),
            workspace_ttl=_env_int("AGENT_WORKSPACE_TTL", 7_200),
            run_timeout=_env_int("AGENT_RUN_TIMEOUT", 600),
            sandbox_user=sandbox_user,
            workspace_base=_env_str("AGENT_WORKSPACE_BASE", f"/home/{sandbox_user}/workspaces"),
            playwright_browsers_path=_env_str("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"),
            cookies_dir=_env_str("COOKIES_DIR", "/root/cookies"),
            cookie_domain_files=dict(DEFAULT_COOKIE_DOMAIN_FILES),
            stale_workspace_ttl=_env_int("STALE_WORKSPACE_TTL", 86_400),
            telegram_media_max_bytes=_env_int("TELEGRAM_MEDIA_MAX_BYTES", 48 * 1024 * 1024),
            analysis_max_bytes=_env_int("AGENT_ANALYSIS_MAX_BYTES", 20 * 1024 * 1024),
            search_timeout=_env_int("AGENT_SEARCH_TIMEOUT", 20),
            scrape_timeout=_env_int("AGENT_SCRAPE_TIMEOUT", 25),
            context_window=_env_int("AGENT_CONTEXT_WINDOW", 10),
            context_max_chars=_env_int("AGENT_CONTEXT_MAX_CHARS", 1_500),
            sonnet_max_tokens=_env_int("AGENT_SONNET_MAX_TOKENS", 32_768),
            sonnet_timeout=_env_int("AGENT_SONNET_TIMEOUT", 120),
            tool_result_max_chars=_env_int("AGENT_TOOL_RESULT_MAX_CHARS", 5_000),
            old_tool_result_max_chars=_env_int("AGENT_OLD_TOOL_RESULT_MAX_CHARS", 1_200),
            scrape_max_chars=_env_int("AGENT_SCRAPE_MAX_CHARS", 4_500),
            search_max_results=_env_int("AGENT_SEARCH_MAX_RESULTS", 5),
            search_snippet_chars=_env_int("AGENT_SEARCH_SNIPPET_CHARS", 350),
            classify_max_tokens=_env_int("AGENT_CLASSIFY_MAX_TOKENS", 512),
            classify_timeout=_env_int("AGENT_CLASSIFY_TIMEOUT", 20),
            workspace_flush_interval=_env_int("AGENT_WORKSPACE_FLUSH_INTERVAL", 2),
            video_download_timeout=_env_int("AGENT_VIDEO_DOWNLOAD_TIMEOUT", 120),
            debounce_window=_env_int("AGENT_DEBOUNCE_WINDOW", 6),
            debounce_max_repeats=_env_int("AGENT_DEBOUNCE_MAX_REPEATS", 2),
        )

        storage = StorageAndLimitsSettings(
            db_path=_env_str("DB_PATH", os.path.join(BASE_DIR, "bot_data.db")),
            db_busy_timeout_ms=_env_int("DB_BUSY_TIMEOUT_MS", 5_000),
            db_encryption_key=_env_str("DB_ENCRYPTION_KEY", ""),
            prompt_log_retention_days=_env_int("PROMPT_LOG_RETENTION_DAYS", 30),
            keyhunter_db=_env_str("KEYHUNTER_DB", "/root/keyhunter/keyhunter.db"),
            nano_keys_db=_env_str("NANO_KEYS_DB", os.path.join(BASE_DIR, "nano_keys.db")),
            bot_log_path=_env_str("BOT_LOG_PATH", os.path.join(BASE_DIR, "bot.log")),
            random_gif_dir=_env_str("RANDOM_GIF_DIR", os.path.join(BASE_DIR, "media", "random_gifs")),
            model_cache_ttl=_env_float("MODEL_CACHE_TTL", 3_600.0),
            nano_key_sync_interval=_env_int("NANO_KEY_SYNC_INTERVAL", 300),
            membership_cache_ttl=_env_float("MEMBERSHIP_CACHE_TTL", 30.0),
            redis_url=_env_str("REDIS_URL", "redis://localhost:6379"),
            omni_proxy=_env_str("OMNI_PROXY", ""),
            figma_token=_env_str("FIGMA_TOKEN", ""),
            figma_api_base_url=_env_url("FIGMA_API_BASE_URL", "https://api.figma.com/v1"),
            figma_bridge_secret=_env_str("FIGMA_BRIDGE_SECRET", ""),
            figma_bridge_host=_env_str("FIGMA_BRIDGE_HOST", "0.0.0.0"),
            figma_bridge_port=_env_int("FIGMA_BRIDGE_PORT", 7432),
            firecrawl_search_url=_env_str("FIRECRAWL_SEARCH_URL", "https://api.firecrawl.dev/v2/search"),
            firecrawl_scrape_url=_env_str("FIRECRAWL_SCRAPE_URL", "https://api.firecrawl.dev/v2/scrape"),
            jina_reader_base_url=_env_url("JINA_READER_BASE_URL", "https://r.jina.ai"),
            r34_danbooru_url=_env_url("R34_DANBOORU_URL", "https://danbooru.donmai.us"),
            r34_yandere_url=_env_url("R34_YANDERE_URL", "https://yande.re"),
            r34_konachan_url=_env_url("R34_KONACHAN_URL", "https://konachan.com"),
            r34_e621_url=_env_url("R34_E621_URL", "https://e621.net"),
            r34_safebooru_url=_env_url("R34_SAFEBOORU_URL", "https://safebooru.org"),
            r34_api_timeout=_env_int("R34_API_TIMEOUT", 10),
            r34_total_timeout=_env_int("R34_TOTAL_TIMEOUT", 35),
            r34_max_count=_env_int("R34_MAX_COUNT", 99),
            r34_zip_threshold=_env_int("R34_ZIP_THRESHOLD", 20),
            r34_album_size=_env_int("R34_ALBUM_SIZE", 10),
            r34_album_delay=_env_float("R34_ALBUM_DELAY", 1.5),
            r34_download_concurrency=_env_int("R34_DOWNLOAD_CONCURRENCY", 5),
            r34_zip_max_bytes=_env_int("R34_ZIP_MAX_BYTES", 45 * 1024 * 1024),
            r34_cooldown_seconds=_env_int("R34_COOLDOWN_SECONDS", 15),
            max_document_upload_bytes=_env_int("MAX_DOCUMENT_UPLOAD_BYTES", 5_000_000),
            max_text_document_bytes=_env_int("MAX_TEXT_DOCUMENT_BYTES", 80_000),
            max_zip_text_bytes=_env_int("MAX_ZIP_TEXT_BYTES", 200_000),
            max_zip_text_file_bytes=_env_int("MAX_ZIP_TEXT_FILE_BYTES", 50_000),
            max_zip_files=_env_int("MAX_ZIP_FILES", 20),
            max_zip_declared_bytes=_env_int("MAX_ZIP_DECLARED_BYTES", 5_000_000),
            max_zip_entry_declared_bytes=_env_int("MAX_ZIP_ENTRY_DECLARED_BYTES", 1_000_000),
            video_analysis_max_bytes=_env_int("VIDEO_ANALYSIS_MAX_BYTES", 20 * 1024 * 1024),
            file_cache_ttl_seconds=_env_int("FILE_CACHE_TTL_SECONDS", 3_600),
            media_context_window=_env_int("MEDIA_CONTEXT_WINDOW", 20),
            max_tracked_draw_messages=_env_int("MAX_TRACKED_DRAW_MESSAGES", 120),
            max_tracked_code_messages=_env_int("MAX_TRACKED_CODE_MESSAGES", 60),
            max_history_messages=_env_int("MAX_HISTORY_MESSAGES", 100),
            full_access_chat_image_cooldown=_env_int("FULL_ACCESS_CHAT_IMAGE_COOLDOWN", 10),
            image_cooldown_seconds=_env_int("IMAGE_COOLDOWN_SECONDS", 10),
            text_cooldown_seconds=_env_float("TEXT_COOLDOWN_SECONDS", 5 / 3),
            tts_cooldown_seconds=_env_int("TTS_COOLDOWN_SECONDS", 10),
            video_cooldown_seconds=_env_int("VIDEO_COOLDOWN_SECONDS", 20),
            sticker_cache_ttl=_env_int("STICKER_CACHE_TTL", 86_400),
            kirieshki_sticker_chance=_env_float("KIRIESHKI_STICKER_CHANCE", 0.003),
            perma_sticker_chance=_env_float("PERMA_STICKER_CHANCE", 0.003),
            random_gif_chance=_env_float("RANDOM_GIF_CHANCE", 0.004),
            random_media_min_interval=_env_int("RANDOM_MEDIA_MIN_INTERVAL", 10),
            sticker_chat_id=_env_int("STICKER_CHAT_ID", full_access_chat_id),
            kirieshki_sticker_set=_env_str("KIRIESHKI_STICKER_SET", "kirieshkikirieshki"),
            perma_sticker_set=_env_str("PERMA_STICKER_SET", "SHCHperma9740"),
            news_emoji_ids=_env_json_dict("NEWS_EMOJI_IDS_JSON", DEFAULT_NEWS_EMOJI_IDS),
        )

        return cls(
            telegram=telegram,
            llm=llm,
            media=media,
            music=music,
            voice=voice,
            upscale=upscale,
            agent=agent,
            storage=storage,
            prompts=PromptsSettings(),
        )


settings = Settings.from_env(os.path.join(BASE_DIR, ".env"))
