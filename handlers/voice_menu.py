"""Voice Lab UI menus, keyboards, and preset voice lists backed by settings.py."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from handlers.tg_send import reply_kwargs_for_message as _reply_kwargs  # noqa: F401
from settings import settings as _settings

VOICE_MENU_TEXT = (
    "<b>Голос и аудио</b>\n"
    "Озвучка, клоны, дизайн голоса, музыка, звуки, очистка, смена голоса и распознавание речи."
)

_DEFAULT_VOICES = _settings.voice.default_voices
_DEFAULT_VOICE_IDS = frozenset(voice_id for _, voice_id in _DEFAULT_VOICES)
_VOICE_CHANGER_DEFAULTS = tuple(voice for voice in _DEFAULT_VOICES if voice[0] in {"Rachel", "Bella", "Adam"})


def _main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Озвучить текст", callback_data="voice:tts")],
        [InlineKeyboardButton(text="Мои голоса", callback_data="voice:my"), InlineKeyboardButton(text="Дизайн голоса", callback_data="voice:design")],
        [InlineKeyboardButton(text="Музыка", callback_data="voice:music"), InlineKeyboardButton(text="Звуки", callback_data="voice:sfx")],
        [InlineKeyboardButton(text="Очистить шум", callback_data="voice:iso"), InlineKeyboardButton(text="Распознать речь", callback_data="voice:stt")],
        [InlineKeyboardButton(text="Voice Changer", callback_data="voice:changer"), InlineKeyboardButton(text="Сменить голос", callback_data="voice:change")],
        [InlineKeyboardButton(text="Настройки", callback_data="voice:settings")],
        [InlineKeyboardButton(text="Главное меню", callback_data="menu:home"), InlineKeyboardButton(text="Закрыть", callback_data="menu:close")],
    ])


def _settings_keyboard(user_settings: dict) -> InlineKeyboardMarkup:
    ml = _settings.voice.model_labels
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"Модель: {ml.get(user_settings['tts_model'], user_settings['tts_model'])}", callback_data="voice:set_model")],
        [InlineKeyboardButton(text=f"Стабильность: {int(user_settings['stability']*100)}%", callback_data="voice:set_stability")],
        [InlineKeyboardButton(text=f"Похожесть: {int(user_settings['similarity_boost']*100)}%", callback_data="voice:set_similarity")],
        [InlineKeyboardButton(text=f"Стиль: {int(user_settings['style']*100)}%", callback_data="voice:set_style")],
        [InlineKeyboardButton(text=f"Скорость: {user_settings['speed']}x", callback_data="voice:set_speed")],
        [InlineKeyboardButton(text="Назад", callback_data="voice:main")],
    ])


def _tts_voice_keyboard(user_voices: list[dict]) -> InlineKeyboardMarkup:
    buttons = []
    for v in user_voices[:20]:
        buttons.append([InlineKeyboardButton(text=f"{v['name']} ({v['tier']})", callback_data=f"voice:tts_sel:{v['voice_id']}")])
    for name, voice_id in _DEFAULT_VOICES:
        buttons.append([InlineKeyboardButton(text=f"{name}", callback_data=f"voice:tts_sel:{voice_id}")])
    buttons.append([InlineKeyboardButton(text="Назад", callback_data="voice:main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _voice_info_keyboard(voice_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Прослушать", callback_data=f"voice:preview:{voice_id}")],
        [InlineKeyboardButton(text="Удалить", callback_data=f"voice:delete_ask:{voice_id}")],
        [InlineKeyboardButton(text="Назад", callback_data="voice:my")],
    ])


def _voice_picker_keyboard(voices: list[dict], prefix: str = "vc") -> InlineKeyboardMarkup:
    """Build keyboard to pick a target voice for voice changer."""
    buttons = []
    for v in voices[:30]:
        buttons.append([InlineKeyboardButton(text=f"{v['name']}", callback_data=f"{prefix}:{v['voice_id']}")])
    for name, voice_id in _VOICE_CHANGER_DEFAULTS:
        if not any(voice["voice_id"] == voice_id for voice in voices):
            buttons.append([InlineKeyboardButton(text=f"{name} (встр.)", callback_data=f"{prefix}:{voice_id}")])
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="voice:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)
