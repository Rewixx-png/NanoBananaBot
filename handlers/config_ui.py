"""Inline configuration menus for Image/NSFW/TTS generation backed by settings.py."""

from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import TEXT_ONLY_CHAT_ID
from settings import settings as _settings
from state import pending_nsfw_configs, pending_tts_configs

_TEMP_OPTIONS = list(_settings.media.temp_options)

_NSFW_STEPS = list(_settings.media.nsfw_presets['steps'])
_NSFW_CFG = list(_settings.media.nsfw_presets['cfg'])
_NSFW_SIZES = list(_settings.media.nsfw_presets['sizes'])
_NSFW_DEFAULT_NEG = _settings.media.nsfw_presets['default_neg']
_NSFW_SCHEDULERS = list(_settings.media.nsfw_presets['schedulers'])
_NSFW_CLIP_SKIP = list(_settings.media.nsfw_presets['clip_skip'])
_NSFW_PAG = list(_settings.media.nsfw_presets['pag'])
_NSFW_RESCALE = list(_settings.media.nsfw_presets['rescale'])

_TTS_LANGS = list(_settings.media.tts_presets['langs'])
_TTS_TEMPS = list(_settings.media.tts_presets['temps'])
TTS_VOICES = list(_settings.media.tts_presets['voices'])

_NSFW_CFG_DEFAULTS: dict[str, Any] = dict(_settings.media.nsfw_presets['defaults'])

_NSFW_KEYBOARD_LAYOUT = (
    ('actions',      False, (('Промпт', 'prompt'), ('Негативный промпт', 'neg'))),
    ('header',       False, '— Шаги —'),
    ('options',      False, ('steps',     _NSFW_STEPS)),
    ('header',       False, '— CFG Scale —'),
    ('options',      False, ('cfg',       _NSFW_CFG)),
    ('header',       False, '— Размер —'),
    ('chunked',      False, ('size',      _NSFW_SIZES, 3)),
    ('header',       True,  '— Количество изображений —'),
    ('options',      True,  ('batch',     tuple(range(1, 5)))),
    ('header',       True,  '— Планировщик (Sampler) —'),
    ('chunked',      True,  ('scheduler', _NSFW_SCHEDULERS, 3)),
    ('header',       True,  '— CLIP Skip —'),
    ('options',      True,  ('clip_skip', _NSFW_CLIP_SKIP)),
    ('header',       True,  '— PAG Scale (улучшение качества) —'),
    ('options',      True,  ('pag_scale', _NSFW_PAG)),
    ('header',       True,  '— Guidance Rescale —'),
    ('options',      True,  ('rescale',   _NSFW_RESCALE)),
    ('special_wai',  True,  None),
    ('generate',     False, 'Сгенерировать'),
)

_TTS_CFG_DEFAULTS: dict[str, Any] = dict(_settings.media.tts_presets['defaults'])

_TTS_KEYBOARD_LAYOUT = (
    ('actions',  False, (('Текст', 'prompt'), ('Сцена', 'scene'))),
    ('actions',  False, (('Стиль', 'style'), ('Темп', 'pace'), ('Акцент', 'accent'))),
    ('header',   False, '— Температура —'),
    ('options',  False, ('temp',  _TTS_TEMPS)),
    ('header',   False, '— Язык —'),
    ('options',  False, ('lang',  _TTS_LANGS)),
    ('header',   False, '— Голос —'),
    ('chunked',  False, ('voice', TTS_VOICES, 3)),
    ('preview',  False, 'Прослушать голос'),
    ('generate', False, 'Сгенерировать'),
)

_SUNO_CFG_DEFAULTS: dict[str, Any] = dict(_settings.music.suno_presets['defaults'])
_LYRIA_CFG_DEFAULTS: dict[str, Any] = dict(_settings.music.lyria_presets['defaults'])


def _temp_message() -> str:
    lines = [
        'Выберите температуру генерации:\n',
        'Температура влияет на то, насколько точно модель следует промпту.',
        'Диапазон: 0.1 (точно) - 2.0 (творческий хаос)\n',
    ]
    for val, label, desc in _TEMP_OPTIONS:
        lines.append(f'{label} ({val}): {desc}')
    return '\n'.join(lines)


def _temp_keyboard(request_id: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f'{label} ({val})', callback_data=f'ptmp:{request_id}:{i}')]
        for i, (val, label, _) in enumerate(_TEMP_OPTIONS)
    ]
    rows.append([
        InlineKeyboardButton(text='Назад', callback_data=f'imgback:{request_id}'),
        InlineKeyboardButton(text='Отмена', callback_data=f'imgcancel:{request_id}'),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _providers_keyboard(request_id: str, chat_id: int, photo_count: int = 0) -> InlineKeyboardMarkup:
    from handlers.media_gen import PROVIDER_MODELS
    all_providers = ['gemini', 'flux', 'nsfw'] if chat_id == TEXT_ONLY_CHAT_ID else ['gemini', 'gpt', 'flux', 'nsfw']
    providers = [p for p in all_providers if PROVIDER_MODELS.get(p)]
    labels = {'gemini': 'Gemini', 'gpt': 'GPT', 'flux': 'FLUX', 'nsfw': 'Replicate'}
    photo_label = f' · {photo_count} фото' if photo_count > 1 else ''
    rows = [[
        InlineKeyboardButton(
            text=labels[p] + (photo_label if p not in ('flux', 'nsfw') else ''),
            callback_data=f'imgprov:{request_id}:{p}',
        )
        for p in providers
    ]]
    rows.append([InlineKeyboardButton(text='Отмена', callback_data=f'imgcancel:{request_id}')])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _nsfw_default_cfg(model: str) -> dict:
    if 'flux' in model:
        return {'steps': 28, 'cfg': 3.5, 'size': '1024x1024', 'neg': ''}
    return {
        **_NSFW_CFG_DEFAULTS,
        'neg': _NSFW_DEFAULT_NEG,
    }


def _nsfw_cfg_text(request_id: str) -> str:
    d = pending_nsfw_configs.get(request_id, {})
    cfg = d.get('cfg', {})
    prompt = d.get('prompt', '')[:100]
    neg_full = cfg.get('neg', '')
    neg = neg_full[:150]
    label = d.get('label', 'NSFW')
    neg_display = f'"{neg}{"..." if len(neg_full) > 150 else ""}"' if neg_full else 'не задан (стандартный)'
    is_wai = 'flux' not in d.get('model', '')
    extra = ''
    if is_wai:
        extra = (
            f"\n\nКол-во: {cfg.get('batch', 1)} шт  |  Планировщик: {cfg.get('scheduler', 'DPM++ 2M Karras')}\n"
            f"CLIP Skip: {cfg.get('clip_skip', 2)}  |  PAG: {cfg.get('pag_scale', 0)}  |  Rescale: {cfg.get('rescale', 1.0)}\n"
            f"Препромпт: {'вкл' if cfg.get('prepend', True) else 'выкл'}  |  Seed: {cfg.get('seed', -1)}"
        )
    return (
        f'{label}\n\nПромпт:\n"{prompt}"\n\nНегативный промпт:\n{neg_display}\n\n'
        f"Шаги: {cfg.get('steps', 28)}  |  CFG: {cfg.get('cfg', 7.0)}  |  Размер: {cfg.get('size', '896x1152')}{extra}"
    )


def _cfg_keyboard(request_id: str, pending_dict: dict, layout: tuple, defaults: dict, prefix: str, is_wai: bool = True) -> InlineKeyboardMarkup:
    """Build config keyboard from declarative layout data."""
    d = pending_dict.get(request_id, {})
    cfg = d.get('cfg', {})

    def _norm_opt(v):
        return v if isinstance(v, tuple) else (str(v), v)

    def _checked(cb_val, current):
        return '✓ ' if str(cb_val) == str(current) else ''

    def _option_row(field, values, current):
        return [
            InlineKeyboardButton(
                text=f'{_checked(_norm_opt(v)[1], current)}{_norm_opt(v)[0]}',
                callback_data=f'{prefix}cfg:{request_id}:{field}:{_norm_opt(v)[1]}',
            )
            for v in values
        ]

    rows: list[list[InlineKeyboardButton]] = []
    for kind, wai_only, payload in layout:
        if wai_only and not is_wai:
            continue
        if kind == 'actions':
            rows.append([InlineKeyboardButton(text=t, callback_data=f'{prefix}input:{request_id}:{s}') for t, s in payload])
        elif kind == 'header':
            rows.append([InlineKeyboardButton(text=payload, callback_data='noop')])
        elif kind == 'options':
            field, values = payload
            rows.append(_option_row(field, values, cfg.get(field, defaults[field])))
        elif kind == 'chunked':
            field, values, chunk = payload
            cur = cfg.get(field, defaults[field])
            for i in range(0, len(values), chunk):
                rows.append(_option_row(field, values[i:i + chunk], cur))
        elif kind == 'special_wai':
            cur_pre = cfg.get('prepend', True)
            cur_seed = cfg.get('seed', -1)
            rows.append([
                InlineKeyboardButton(
                    text=f"Препромпт: {'вкл' if cur_pre else 'выкл'}",
                    callback_data=f"{prefix}cfg:{request_id}:prepend:{'0' if cur_pre else '1'}",
                ),
                InlineKeyboardButton(text=f'Seed: {cur_seed}', callback_data=f'{prefix}input:{request_id}:seed'),
            ])
        elif kind == 'preview':
            rows.append([InlineKeyboardButton(text=payload, callback_data=f'{prefix}prev:{request_id}')])
        elif kind == 'generate':
            rows.append([InlineKeyboardButton(text=payload, callback_data=f'{prefix}gen:{request_id}')])
    if prefix == 'tts':
        rows.append([
            InlineKeyboardButton(text='Назад', callback_data=f'ttsback:{request_id}'),
            InlineKeyboardButton(text='Отмена', callback_data=f'ttsabort:{request_id}'),
        ])
    elif prefix == 'nsfw':
        rows.append([
            InlineKeyboardButton(text='Назад', callback_data=f'nsfwback:{request_id}'),
            InlineKeyboardButton(text='Отмена', callback_data=f'imgcancel:{request_id}'),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _nsfw_cfg_keyboard(request_id: str) -> InlineKeyboardMarkup:
    d = pending_nsfw_configs.get(request_id, {})
    is_wai = 'flux' not in d.get('model', '')
    return _cfg_keyboard(request_id, pending_nsfw_configs, _NSFW_KEYBOARD_LAYOUT, _NSFW_CFG_DEFAULTS, 'nsfw', is_wai)


def _tts_cfg_keyboard(request_id: str) -> InlineKeyboardMarkup:
    return _cfg_keyboard(request_id, pending_tts_configs, _TTS_KEYBOARD_LAYOUT, _TTS_CFG_DEFAULTS, 'tts')


def _prompt_ai_keyboard(request_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='Использовать промпт', callback_data=f'puse:{request_id}')],
        [
            InlineKeyboardButton(text='Другой вариант', callback_data=f'pother:{request_id}'),
            InlineKeyboardButton(text='Мой промпт', callback_data=f'pbase:{request_id}'),
        ],
        [InlineKeyboardButton(text='Отмена', callback_data=f'imgcancel:{request_id}')],
    ])


def _tts_cfg_text(request_id: str) -> str:
    d = pending_tts_configs.get(request_id, {})
    cfg = d.get('cfg', {})
    prompt = d.get('prompt', '')[:100]
    label = d.get('label', 'TTS')
    scene = cfg.get('scene', '')[:50]
    style = cfg.get('style', '')[:50]
    pace = cfg.get('pace', '')[:50]
    accent = cfg.get('accent', '')[:50]
    extra = ''
    if scene:
        extra += f'\nСцена: "{scene}..."'
    if style:
        extra += f'\nСтиль: "{style}..."'
    if pace:
        extra += f'\nТемп: "{pace}..."'
    if accent:
        extra += f'\nАкцент: "{accent}..."'
    return (
        f'{label}\n\nТекст:\n"{prompt}"\n\n'
        f"Голос: {cfg.get('voice', 'Puck')}\nТемпература: {cfg.get('temp', 1.0)}\n"
        f"Язык: {cfg.get('lang', 'ru-RU')}{extra}"
    )
