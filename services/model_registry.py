"""Dynamic media-generation model registry backed by settings.py defaults."""

import logging

from services.gemini_image import fetch_gemini_image_models
from services.openai_service import fetch_openai_image_models
from services.replicate import fetch_replicate_image_models
from settings import settings

logger = logging.getLogger(__name__)

REPLICATE_MENU_LIMIT = settings.media.replicate_menu_limit

PROVIDER_MODELS: dict = {
    "gemini": [(label, key) for (key, label, _real) in settings.media.default_image_models["gemini"]],
    "gpt": [],  # populated dynamically by refresh_models() via OpenAI API
    "flux": [(label, key) for (key, label, _real) in settings.media.default_image_models["flux"]],
    "nsfw": [(label, key) for (key, label, _real) in settings.media.default_image_models["nsfw"]],
}

MODEL_TO_REAL: dict = {
    key: (provider, real_id)
    for provider, items in settings.media.default_image_models.items()
    for (key, _label, real_id) in items
}

VEO_MODELS: dict = dict(settings.media.default_veo_models)
TTS_MODELS: dict = dict(settings.media.default_tts_models)


async def refresh_models() -> None:
    """Refresh live Gemini/OpenAI/Replicate/Veo/TTS catalogs into the shared dicts."""
    gemini_models = await fetch_gemini_image_models()
    if gemini_models:
        PROVIDER_MODELS["gemini"] = [(label, f"gi{i}") for i, (label, _) in enumerate(gemini_models)]
        for i, (_, model_id) in enumerate(gemini_models):
            MODEL_TO_REAL[f"gi{i}"] = ("gemini", model_id)

    openai_models = await fetch_openai_image_models()
    if openai_models:
        PROVIDER_MODELS["gpt"] = [(label, f"oi{i}") for i, (label, _) in enumerate(openai_models)]
        for i, (_, model_id) in enumerate(openai_models):
            MODEL_TO_REAL[f"oi{i}"] = ("gpt", model_id)

    replicate_models = await fetch_replicate_image_models()
    if replicate_models:
        custom_models = [(label, real_id) for (_key, label, real_id) in settings.media.default_image_models["nsfw"]]
        all_models = list(custom_models)
        custom_paths = {p for (_, p) in custom_models}
        for label, path in replicate_models:
            if path not in custom_paths:
                all_models.append((label, path))
        all_models = all_models[:REPLICATE_MENU_LIMIT]
        PROVIDER_MODELS["nsfw"] = [(label, f"rep{i}") for i, (label, _) in enumerate(all_models)]
        for i, (_, model_id) in enumerate(all_models):
            MODEL_TO_REAL[f"rep{i}"] = ("nsfw", model_id)

    from services.audio_service import fetch_gemini_tts_models
    from services.video_service import fetch_veo_models

    veo_models = await fetch_veo_models()
    if veo_models:
        for key in [k for k in VEO_MODELS if k.startswith(("veo", "omni"))]:
            del VEO_MODELS[key]
        for i, (label, model_id) in enumerate(veo_models):
            VEO_MODELS[f"veo{i}"] = (label, model_id)

    tts_models = await fetch_gemini_tts_models()
    if tts_models:
        for i, (label, model_id) in enumerate(tts_models):
            TTS_MODELS[f"tts{i}"] = (label, model_id)

    logger.info(
        "Models refreshed: Gemini=%d GPT=%d Veo=%d TTS=%d",
        len(PROVIDER_MODELS["gemini"]),
        len(PROVIDER_MODELS["gpt"]),
        len(VEO_MODELS),
        len(TTS_MODELS),
    )
