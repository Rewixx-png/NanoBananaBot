"""Backward-compatible flat configuration facade backed by `settings.py`.

Prefer importing `from settings import settings` in new code; legacy module-level
constants remain exported here so existing callers and tests keep working.
"""

from settings import BASE_DIR, Settings, settings

# ── Telegram core & access control ────────────────────────────────────────
BOT_TOKEN = settings.telegram.bot_token
BOT_TOKEN_2 = settings.telegram.bot_token_2
TELEGRAM_API_URL = settings.telegram.api_url
TELEGRAM_API_IS_LOCAL = settings.telegram.api_is_local
DUAL_HISTORY_SIZE = settings.telegram.dual_history_size

CHAT_ID = settings.telegram.chat_id
TEXT_ONLY_CHAT_ID = settings.telegram.text_only_chat_id
FULL_ACCESS_CHAT_ID = settings.telegram.full_access_chat_id
ALLOWED_USER_IDS = set(settings.telegram.allowed_user_ids)
BANNED_USER_IDS = set(settings.telegram.banned_user_ids)
OWNER_USER_ID = settings.telegram.owner_user_id
OWNER_ALT_IDS = set(settings.telegram.owner_alt_ids)
ADMIN_IDS = set(settings.telegram.admin_ids)

OWNER_NAME = settings.telegram.owner_name
OWNER_USERNAME = settings.telegram.owner_username
OWNER_ALIASES = settings.telegram.owner_aliases
BOT_DISPLAY_NAME = settings.telegram.bot_display_name
BOT_USERNAMES = settings.telegram.bot_usernames
BOT2_USERNAME = settings.telegram.bot2_username

DAILY_GEN_LIMIT = settings.telegram.daily_gen_limit
PAYMENT_USERNAME = settings.telegram.payment_username
PAYMENT_INFO = settings.telegram.payment_info

# ── Figma ─────────────────────────────────────────────────────────────────
FIGMA_TOKEN = settings.storage.figma_token
FIGMA_API_BASE_URL = settings.storage.figma_api_base_url
FIGMA_BRIDGE_SECRET = settings.storage.figma_bridge_secret
FIGMA_BRIDGE_HOST = settings.storage.figma_bridge_host
FIGMA_BRIDGE_PORT = settings.storage.figma_bridge_port

# ── OmniRoute & LLM routing ───────────────────────────────────────────────
OMNIROUTE_BASE_URL = settings.llm.omniroute_base_url
OMNIROUTE_API_KEY = settings.llm.omniroute_api_key
OMNIROUTE_AGENT_MODEL = settings.llm.omniroute_agent_model
OMNIROUTE_VISION_MODEL = settings.llm.omniroute_vision_model
OMNIROUTE_APP_TITLE = settings.llm.omniroute_app_title
OMNIROUTE_TIMEOUT = settings.llm.omniroute_timeout
AGY_CLI_BIN = settings.llm.agy_cli_bin
AGY_DIRECT_MODE = settings.llm.agy_direct_mode
AGY_EFFORT = settings.llm.agy_effort
AGY_REUSE_CONVERSATION = settings.llm.agy_reuse_conversation
FAST_CHAT_ENABLED = settings.llm.fast_chat_enabled

# ── OpenRouter ────────────────────────────────────────────────────────────
OPENROUTER_BASE_URL = settings.llm.openrouter_base_url
OPENROUTER_API_KEY = settings.llm.openrouter_api_key
OPENROUTER_TEXT_MODEL = settings.llm.openrouter_text_model
OPENROUTER_VISION_MODEL = settings.llm.openrouter_vision_model
OPENROUTER_IMAGE_MODEL = settings.llm.openrouter_image_model
OPENROUTER_APP_TITLE = settings.llm.openrouter_app_title
OPENROUTER_POLICY_COOLDOWN_SECONDS = settings.llm.openrouter_policy_cooldown_seconds

# ── Photo & video vision settings ─────────────────────────────────────────
PHOTO_ANALYSIS_TIMEOUT = settings.llm.photo_analysis_timeout
PHOTO_ANALYSIS_MAX_TOKENS = settings.llm.photo_analysis_max_tokens
VIDEO_VISION_MAX_FRAMES = settings.llm.video_vision_max_frames
VISION_MAX_IMAGE_SIDE = settings.llm.vision_max_image_side
PHOTO_ANALYSIS_MODEL_LABEL = settings.llm.photo_analysis_model_label

NEWS_EMOJI_IDS = dict(settings.storage.news_emoji_ids)
NEWS_EMOJI_EYES_ID = NEWS_EMOJI_IDS["eyes"]
NEWS_EMOJI_WORKING_ID = NEWS_EMOJI_IDS["working"]
PHOTO_ANALYSIS_STATUS_HTML = (
    f'<tg-emoji emoji-id="{NEWS_EMOJI_EYES_ID}">👀</tg-emoji> <b>Анализирую фото</b>\n'
    f'└ <i>{PHOTO_ANALYSIS_MODEL_LABEL}</i>\n'
    f'<tg-emoji emoji-id="{NEWS_EMOJI_WORKING_ID}">⌛</tg-emoji> <i>Работаю...</i>'
)

# ── Providers, endpoints, models, and retry policy ────────────────────────
MVSEP_API_TOKEN = settings.voice.mvsep_api_token
MVSEP_BASE_URL = settings.voice.mvsep_base_url

OPENAI_API_KEY = settings.media.openai_api_key
OPENAI_BASE_URL = settings.media.openai_base_url
OPENAI_IMAGE_MODEL = settings.media.openai_image_model
OPENAI_IMAGE_FALLBACK_MODEL = settings.media.openai_image_fallback_model
OPENAI_TIMEOUT = settings.media.openai_timeout

GEMINI_BASE_URL = settings.llm.gemini_base_url
GEMINI_MULTIMODAL_MODEL = settings.llm.gemini_multimodal_model
GEMINI_IMAGE_MODEL = settings.media.gemini_image_model
GEMINI_TTS_MODEL = settings.media.gemini_tts_model
GEMINI_PROMPT_MODELS = settings.llm.gemini_prompt_models
VEO_DEFAULT_MODEL = settings.media.veo_default_model
OMNI_VIDEO_MODEL = settings.media.omni_video_model

WEB_SEARCH_TEXT_MODEL_FALLBACKS = settings.llm.web_search_text_model_fallbacks
CODE_GEN_MODELS = settings.llm.code_gen_models
CODE_GEN_MAX_OUTPUT_TOKENS = settings.llm.code_gen_max_output_tokens
CODE_GEN_TIMEOUT = settings.llm.code_gen_timeout

DEEPSEEK_BASE_URL = settings.llm.deepseek_base_url
DEEPSEEK_API_KEY = settings.llm.deepseek_api_key
DEEPSEEK_MODEL = settings.llm.deepseek_model
DEEPSEEK_KEY_COOLDOWN = settings.llm.deepseek_key_cooldown
DEEPSEEK_CNY_TO_USD = settings.llm.deepseek_cny_to_usd
DEEPSEEK_MIN_BALANCE_USD = settings.llm.deepseek_min_balance_usd

GROQ_BASE_URL = settings.llm.groq_base_url
GROQ_MODEL = settings.llm.groq_model
GROQ_CLASSIFIER_MODEL = settings.llm.groq_classifier_model
GROQ_REASONING_EFFORT = settings.llm.groq_reasoning_effort

ELEVENLABS_BASE_URL = settings.voice.elevenlabs_base_url
ELEVENLABS_COOLDOWN_SECONDS = settings.voice.elevenlabs_cooldown_seconds
ELEVENLABS_TTS_MODEL = settings.voice.elevenlabs_tts_model
ELEVENLABS_DEFAULT_VOICE_MODEL = settings.voice.elevenlabs_default_voice_model
ELEVENLABS_TTS_TIMEOUT = settings.voice.elevenlabs_tts_timeout
ELEVENLABS_CLONE_TIMEOUT = settings.voice.elevenlabs_clone_timeout
ELEVENLABS_MUSIC_MODEL = settings.voice.elevenlabs_music_model
ELEVENLABS_MUSIC_DURATION_MS = settings.voice.elevenlabs_music_duration_ms
ELEVENLABS_MUSIC_TIMEOUT = settings.voice.elevenlabs_music_timeout
ELEVENLABS_SFX_MODEL = settings.voice.elevenlabs_sfx_model
ELEVENLABS_SFX_TIMEOUT = settings.voice.elevenlabs_sfx_timeout
ELEVENLABS_ISOLATOR_TIMEOUT = settings.voice.elevenlabs_isolator_timeout
ELEVENLABS_VOICE_CHANGER_MODEL = settings.voice.elevenlabs_voice_changer_model
ELEVENLABS_VOICE_CHANGER_TIMEOUT = settings.voice.elevenlabs_voice_changer_timeout
ELEVENLABS_STT_MODEL = settings.voice.elevenlabs_stt_model
ELEVENLABS_VOICE_DESIGN_MODEL = settings.voice.elevenlabs_voice_design_model
ELEVENLABS_STT_TIMEOUT = settings.voice.elevenlabs_stt_timeout
ELEVENLABS_VOICE_DESIGN_TIMEOUT = settings.voice.elevenlabs_voice_design_timeout

AUTO_VOICE_TTS_MODEL = settings.voice.auto_voice_tts_model
AUTO_VOICE_KEYWORDS = settings.voice.auto_voice_keywords
AUTO_VOICE_CAPTION = settings.voice.auto_voice_caption

NVIDIA_IMAGE_BASE_URL = settings.media.nvidia_image_base_url
NVIDIA_IMAGE_MODEL = settings.media.nvidia_image_model
NVIDIA_VISION_BASE_URL = settings.media.nvidia_vision_base_url
NVIDIA_VISION_MODEL = settings.media.nvidia_vision_model
NVIDIA_TIMEOUT = settings.media.nvidia_timeout

FIRECRAWL_SEARCH_URL = settings.storage.firecrawl_search_url
FIRECRAWL_SCRAPE_URL = settings.storage.firecrawl_scrape_url
JINA_READER_BASE_URL = settings.storage.jina_reader_base_url

R34_DANBOORU_URL = settings.storage.r34_danbooru_url
R34_YANDERE_URL = settings.storage.r34_yandere_url
R34_KONACHAN_URL = settings.storage.r34_konachan_url
R34_E621_URL = settings.storage.r34_e621_url
R34_SAFEBOORU_URL = settings.storage.r34_safebooru_url
R34_API_TIMEOUT = settings.storage.r34_api_timeout
R34_TOTAL_TIMEOUT = settings.storage.r34_total_timeout
R34_MAX_COUNT = settings.storage.r34_max_count
R34_ZIP_THRESHOLD = settings.storage.r34_zip_threshold
R34_ALBUM_SIZE = settings.storage.r34_album_size
R34_ALBUM_DELAY = settings.storage.r34_album_delay
R34_DOWNLOAD_CONCURRENCY = settings.storage.r34_download_concurrency
R34_ZIP_MAX_BYTES = settings.storage.r34_zip_max_bytes
R34_COOLDOWN_SECONDS = settings.storage.r34_cooldown_seconds

REPLICATE_BASE_URL = settings.media.replicate_base_url
REPLICATE_COLLECTIONS_URL = settings.media.replicate_collections_url
REPLICATE_DEFAULT_MODEL = settings.media.replicate_default_model
REPLICATE_PREFER_WAIT = settings.media.replicate_prefer_wait
REPLICATE_POLL_INTERVAL = settings.media.replicate_poll_interval
REPLICATE_POLL_ATTEMPTS = settings.media.replicate_poll_attempts
REPLICATE_API_TIMEOUT = settings.media.replicate_api_timeout
REPLICATE_DOWNLOAD_TIMEOUT = settings.media.replicate_download_timeout
REPLICATE_MENU_LIMIT = settings.media.replicate_menu_limit

SUNO_BASE_URL = settings.music.suno_base_url
SUNO_UPLOAD_BASE_URL = settings.music.suno_upload_base_url
SUNO_PLACEHOLDER_CALLBACK = settings.music.suno_placeholder_callback
SUNO_LYRICS_MAX_CHARS = settings.music.suno_lyrics_max_chars
SUNO_POLL_INTERVAL = settings.music.suno_poll_interval
SUNO_POLL_TIMEOUT = settings.music.suno_poll_timeout
SUNO_TIMEOUT = settings.music.suno_timeout
MUSIC_TIMEOUT = settings.music.music_timeout
MUSIC_COOLDOWN_SECONDS = settings.music.music_cooldown_seconds

REDIS_URL = settings.storage.redis_url
OMNI_PROXY = settings.storage.omni_proxy
DB_ENCRYPTION_KEY = settings.storage.db_encryption_key

# ── Agent, cookies, paths, and storage limits ─────────────────────────────
AGENT_MAX_STEPS = settings.agent.max_steps
AGENT_PROJECT_TIMEOUT = settings.agent.project_timeout
AGENT_TIMEOUT_SECONDS = settings.agent.timeout_seconds
AGENT_WORKSPACE_TTL = settings.agent.workspace_ttl
AGENT_RUN_TIMEOUT = settings.agent.run_timeout
AGENT_SANDBOX_USER = settings.agent.sandbox_user
AGENT_WORKSPACE_BASE = settings.agent.workspace_base
PLAYWRIGHT_BROWSERS_PATH = settings.agent.playwright_browsers_path
COOKIES_DIR = settings.agent.cookies_dir
COOKIE_DOMAIN_FILES = dict(settings.agent.cookie_domain_files)


def get_cookie_path(service_or_url: str) -> str | None:
    """Resolve cookie file path under COOKIES_DIR for a domain, service name, or URL."""
    return settings.get_cookie_path(service_or_url)


STALE_WORKSPACE_TTL = settings.agent.stale_workspace_ttl
TELEGRAM_MEDIA_MAX_BYTES = settings.agent.telegram_media_max_bytes
AGENT_ANALYSIS_MAX_BYTES = settings.agent.analysis_max_bytes
AGENT_SEARCH_TIMEOUT = settings.agent.search_timeout
AGENT_SCRAPE_TIMEOUT = settings.agent.scrape_timeout
MODEL_CACHE_TTL = settings.storage.model_cache_ttl
NANO_KEY_SYNC_INTERVAL = settings.storage.nano_key_sync_interval
MEMBERSHIP_CACHE_TTL = settings.storage.membership_cache_ttl

DB_PATH = settings.storage.db_path
DB_BUSY_TIMEOUT_MS = settings.storage.db_busy_timeout_ms
PROMPT_LOG_RETENTION_DAYS = settings.storage.prompt_log_retention_days
KEYHUNTER_DB = settings.storage.keyhunter_db
NANO_KEYS_DB = settings.storage.nano_keys_db
BOT_LOG_PATH = settings.storage.bot_log_path
UPSCALE_MODEL_DIR = settings.upscale.model_dir
RANDOM_GIF_DIR = settings.storage.random_gif_dir

GEMINI_KEY_COOLDOWN_429 = settings.llm.gemini_key_cooldown_429
GEMINI_KEY_COOLDOWN_403 = settings.llm.gemini_key_cooldown_403
MAX_DOCUMENT_UPLOAD_BYTES = settings.storage.max_document_upload_bytes
MAX_TEXT_DOCUMENT_BYTES = settings.storage.max_text_document_bytes
MAX_ZIP_TEXT_BYTES = settings.storage.max_zip_text_bytes
MAX_ZIP_TEXT_FILE_BYTES = settings.storage.max_zip_text_file_bytes
MAX_ZIP_FILES = settings.storage.max_zip_files
MAX_ZIP_DECLARED_BYTES = settings.storage.max_zip_declared_bytes
MAX_ZIP_ENTRY_DECLARED_BYTES = settings.storage.max_zip_entry_declared_bytes
VIDEO_ANALYSIS_MAX_BYTES = settings.storage.video_analysis_max_bytes
FILE_CACHE_TTL_SECONDS = settings.storage.file_cache_ttl_seconds
AGENT_CONTEXT_WINDOW = settings.agent.context_window
AGENT_CONTEXT_MAX_CHARS = settings.agent.context_max_chars
AGENT_SONNET_MAX_TOKENS = settings.agent.sonnet_max_tokens
AGENT_SONNET_TIMEOUT = settings.agent.sonnet_timeout
AGENT_TOOL_RESULT_MAX_CHARS = settings.agent.tool_result_max_chars
AGENT_OLD_TOOL_RESULT_MAX_CHARS = settings.agent.old_tool_result_max_chars
AGENT_SCRAPE_MAX_CHARS = settings.agent.scrape_max_chars
AGENT_SEARCH_MAX_RESULTS = settings.agent.search_max_results
AGENT_SEARCH_SNIPPET_CHARS = settings.agent.search_snippet_chars
AGENT_CLASSIFY_MAX_TOKENS = settings.agent.classify_max_tokens
AGENT_CLASSIFY_TIMEOUT = settings.agent.classify_timeout
MEDIA_CONTEXT_WINDOW = settings.storage.media_context_window
TTS_COOLDOWN_SECONDS = settings.storage.tts_cooldown_seconds
VIDEO_COOLDOWN_SECONDS = settings.storage.video_cooldown_seconds
AGENT_WORKSPACE_FLUSH_INTERVAL = settings.agent.workspace_flush_interval
AGENT_VIDEO_DOWNLOAD_TIMEOUT = settings.agent.video_download_timeout
MAX_TRACKED_DRAW_MESSAGES = settings.storage.max_tracked_draw_messages
MAX_TRACKED_CODE_MESSAGES = settings.storage.max_tracked_code_messages

STICKER_CACHE_TTL = settings.storage.sticker_cache_ttl
KIRIESHKI_STICKER_CHANCE = settings.storage.kirieshki_sticker_chance
PERMA_STICKER_CHANCE = settings.storage.perma_sticker_chance
RANDOM_GIF_CHANCE = settings.storage.random_gif_chance
RANDOM_MEDIA_MIN_INTERVAL = settings.storage.random_media_min_interval
STICKER_CHAT_ID = settings.storage.sticker_chat_id
KIRIESHKI_STICKER_SET = settings.storage.kirieshki_sticker_set
PERMA_STICKER_SET = settings.storage.perma_sticker_set

FULL_ACCESS_CHAT_IMAGE_COOLDOWN = settings.storage.full_access_chat_image_cooldown
IMAGE_COOLDOWN_SECONDS = settings.storage.image_cooldown_seconds
TEXT_COOLDOWN_SECONDS = settings.storage.text_cooldown_seconds
MAX_HISTORY_MESSAGES = settings.storage.max_history_messages
GEMINI_TEXT_TIMEOUT = settings.llm.gemini_text_timeout
GEMINI_VIDEO_TIMEOUT = settings.media.gemini_video_timeout
GEMINI_IMAGE_TIMEOUT = settings.media.gemini_image_timeout
MAX_VIDEO_FRAMES = settings.media.max_video_frames
VIDEO_FPS = settings.media.video_fps
VIDEO_FRAME_SIZE = settings.media.video_frame_size

SYSTEM_PROMPT = settings.prompts.system_prompt
