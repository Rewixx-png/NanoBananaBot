"""Modular dispatch table for agent Telegram callback actions (`send_agent_callback`)."""

import logging
from typing import Awaitable, Callable

from aiogram import types
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

from config import ADMIN_IDS
from handlers.formatting import _clean_plain_reply, format_telegram_html
from handlers.tg_send import safe_send, send_rich_message

logger = logging.getLogger(__name__)

_ADMIN_MTYPES = {
    "tg_pin", "tg_unpin", "tg_delete",
    "tg_set_chat_title", "tg_set_chat_description", "tg_set_chat_photo",
    "tg_invite_link", "tg_export_link",
    "tg_create_forum_topic", "tg_close_forum_topic", "tg_approve_join",
}

_BINARY_SENDERS = {
    "photo": ("send_photo", "photo"),
    "video": ("send_video", "video"),
    "animation": ("send_animation", "animation"),
    "audio": ("send_audio", "audio"),
    "voice": ("send_voice", "voice"),
}


async def _check_admin_permission(mtype: str, message: types.Message, kw: dict) -> bool:
    if mtype not in _ADMIN_MTYPES or message.chat.type == "private":
        return True
    user_id = message.from_user.id if message.from_user else 0
    if user_id in ADMIN_IDS:
        return True
    try:
        member = await message.bot.get_chat_member(message.chat.id, user_id)
        is_chat_admin = member.status in ("administrator", "creator")
    except Exception as exc:
        logger.warning("admin check failed for %s: %s", mtype, exc)
        is_chat_admin = False
    if not is_chat_admin:
        await safe_send(
            message.bot.send_message,
            chat_id=message.chat.id,
            text="Эту команду могут выполнять только администраторы.",
            **kw,
        )
        return False
    return True


async def _cb_text(media: dict, message: types.Message, reply_kwargs: dict, kw: dict) -> None:
    text_body = (media.get("text") or "")[:4000]
    parse_mode = media.get("parse_mode")
    if parse_mode is None:
        sent = await send_rich_message(
            message.bot,
            chat_id=message.chat.id,
            text=text_body,
            message_thread_id=reply_kwargs.get("message_thread_id"),
            reply_parameters={"message_id": message.message_id, "allow_sending_without_reply": True},
        )
        if sent is not None:
            return
    await safe_send(message.bot.send_message, chat_id=message.chat.id, text=text_body, parse_mode=parse_mode, **kw)


async def _cb_inline_buttons(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    raw_text = (media.get("text") or "Выбери:")[:4000]
    text_body = format_telegram_html(raw_text)[:4000]
    rows = media.get("buttons", [])
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=btn.get("text", "?")[:64], url=btn.get("url", "")) for btn in row if btn.get("url")]
        for row in rows if row
    ])
    await safe_send(message.bot.send_message, chat_id=message.chat.id, text=text_body, reply_markup=keyboard, parse_mode="HTML", **kw)


async def _cb_poll(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    from aiogram.types import InputPollOption
    opts = [InputPollOption(text=o[:100]) for o in (media.get("options") or [])[:10]]
    await safe_send(
        message.bot.send_poll,
        chat_id=message.chat.id,
        question=(media.get("question") or "?")[:300],
        options=opts,
        is_anonymous=media.get("is_anonymous", True),
        allows_multiple_answers=media.get("allows_multiple_answers", False),
        **kw,
    )


async def _cb_location(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    lat, lon = media.get("latitude"), media.get("longitude")
    if lat is None or lon is None:
        return
    if media.get("title"):
        await safe_send(
            message.bot.send_venue, chat_id=message.chat.id,
            latitude=float(lat), longitude=float(lon),
            title=media.get("title", "")[:64], address=media.get("address", "")[:256], **kw,
        )
    else:
        await safe_send(message.bot.send_location, chat_id=message.chat.id, latitude=float(lat), longitude=float(lon), **kw)


async def _cb_react(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    from aiogram.types import ReactionTypeEmoji
    await message.bot.set_message_reaction(
        chat_id=message.chat.id,
        message_id=media.get("message_id") or message.message_id,
        reaction=[ReactionTypeEmoji(emoji=media.get("emoji", "👍"))],
    )


async def _cb_pin(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    await message.bot.pin_chat_message(
        chat_id=message.chat.id,
        message_id=media.get("message_id") or message.message_id,
        disable_notification=media.get("disable_notification", False),
    )


async def _cb_delete(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    await message.bot.delete_message(chat_id=message.chat.id, message_id=media.get("message_id"))


async def _cb_forward(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    from_cid = int(media.get("from_chat_id") or message.chat.id)
    if from_cid != message.chat.id:
        logger.warning("tg_forward blocked: cross-chat source %s", from_cid)
        return
    await message.bot.forward_message(chat_id=message.chat.id, from_chat_id=message.chat.id, message_id=media.get("message_id"))


async def _cb_chat_action(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    await message.bot.send_chat_action(chat_id=message.chat.id, action=media.get("action", "typing"))


async def _cb_unpin(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    if media.get("message_id"):
        await message.bot.unpin_chat_message(chat_id=message.chat.id, message_id=media.get("message_id"))
    else:
        await message.bot.unpin_all_chat_messages(chat_id=message.chat.id)


async def _cb_invite_link(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    link = await message.bot.create_chat_invite_link(
        chat_id=message.chat.id, name=media.get("name"),
        expire_date=media.get("expire_date"), member_limit=media.get("member_limit"),
    )
    await safe_send(message.bot.send_message, chat_id=message.chat.id, text=f"Пригласительная ссылка: {link.invite_link}", **kw)


async def _cb_set_bot_photo(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    try:
        photo_buf = BufferedInputFile(media.get("data", b""), filename=media.get("filename", "photo.jpg"))
        await message.bot.set_my_profile_photo(photo=photo_buf)
        await safe_send(message.bot.send_message, chat_id=message.chat.id, text="Аватарка бота обновлена.", **kw)
    except Exception:
        await safe_send(message.bot.send_message, chat_id=message.chat.id, text="Не удалось сменить аватар бота.", **kw)


async def _cb_set_chat_photo(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    try:
        photo_buf = BufferedInputFile(media.get("data", b""), filename=media.get("filename", "photo.jpg"))
        await message.bot.set_chat_photo(chat_id=message.chat.id, photo=photo_buf)
        await safe_send(message.bot.send_message, chat_id=message.chat.id, text="Аватарка беседы обновлена.", **kw)
    except Exception as exc:
        logger.warning("tg_set_chat_photo failed: %s", exc)
        await safe_send(message.bot.send_message, chat_id=message.chat.id, text="Не удалось сменить аватарку.", **kw)


async def _cb_set_chat_description(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    await message.bot.set_chat_description(chat_id=message.chat.id, description=media.get("description", "")[:255])


async def _cb_set_chat_title(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    await message.bot.set_chat_title(chat_id=message.chat.id, title=media.get("title", "")[:255])


async def _cb_copy_message(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    await message.bot.copy_message(
        chat_id=message.chat.id, from_chat_id=message.chat.id,
        message_id=media.get("message_id"), caption=media.get("caption"),
    )


async def _cb_send_animation(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    await safe_send(message.bot.send_animation, chat_id=message.chat.id, animation=media.get("url", ""), caption=(media.get("caption", ""))[:1024], **kw)


async def _cb_send_video_note(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    await safe_send(message.bot.send_video_note, chat_id=message.chat.id, video_note=media.get("file_id", ""), **kw)


async def _cb_send_venue(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    await safe_send(
        message.bot.send_venue, chat_id=message.chat.id,
        latitude=float(media.get("latitude", 0)), longitude=float(media.get("longitude", 0)),
        title=media.get("title", "")[:64], address=media.get("address", "")[:256], **kw,
    )


async def _cb_create_forum_topic(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    topic = await message.bot.create_forum_topic(chat_id=message.chat.id, name=media.get("name", "Новый топик")[:128])
    await safe_send(
        message.bot.send_message, chat_id=message.chat.id,
        text=f"Топик «{topic.name}» создан (thread_id: {topic.message_thread_id})", **kw,
    )


async def _cb_close_forum_topic(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    await message.bot.close_forum_topic(chat_id=message.chat.id, message_thread_id=media.get("message_thread_id"))


async def _cb_get_sticker_set(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    ss = await message.bot.get_sticker_set(name=media.get("name", ""))
    info = f"📦 <b>{ss.title}</b> (@{ss.name})\nСтикеров: {len(ss.stickers)}"
    await safe_send(message.bot.send_message, chat_id=message.chat.id, text=info, parse_mode="HTML", **kw)


async def _cb_approve_join(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    if media.get("approve", True):
        await message.bot.approve_chat_join_request(chat_id=message.chat.id, user_id=media.get("user_id"))
    else:
        await message.bot.decline_chat_join_request(chat_id=message.chat.id, user_id=media.get("user_id"))


async def _cb_export_link(_media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    link = await message.bot.export_chat_invite_link(chat_id=message.chat.id)
    await safe_send(message.bot.send_message, chat_id=message.chat.id, text=f"Ссылка: {link}", **kw)


async def _cb_send_sticker(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    await safe_send(message.bot.send_sticker, chat_id=message.chat.id, sticker=media.get("sticker"), **kw)


async def _cb_send_contact(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    await safe_send(
        message.bot.send_contact, chat_id=message.chat.id,
        phone_number=media.get("phone", ""), first_name=media.get("name", ""),
        last_name=media.get("last_name", ""), **kw,
    )


async def _cb_send_dice(media: dict, message: types.Message, _rk: dict, kw: dict) -> None:
    await safe_send(message.bot.send_dice, chat_id=message.chat.id, emoji=media.get("emoji", "🎲"), **kw)


async def _cb_edit_message(media: dict, message: types.Message, _rk: dict, _kw: dict) -> None:
    await message.bot.edit_message_text(
        chat_id=message.chat.id,
        message_id=media.get("message_id"),
        text=format_telegram_html(media.get("text", ""))[:4096],
        parse_mode="HTML",
    )


_CallbackHandler = Callable[[dict, types.Message, dict, dict], Awaitable[None]]

_DISPATCH: dict[str, _CallbackHandler] = {
    "text": _cb_text,
    "inline_buttons": _cb_inline_buttons,
    "tg_poll": _cb_poll,
    "tg_location": _cb_location,
    "tg_react": _cb_react,
    "tg_pin": _cb_pin,
    "tg_delete": _cb_delete,
    "tg_forward": _cb_forward,
    "tg_chat_action": _cb_chat_action,
    "tg_unpin": _cb_unpin,
    "tg_invite_link": _cb_invite_link,
    "tg_set_bot_photo": _cb_set_bot_photo,
    "tg_set_chat_description": _cb_set_chat_description,
    "tg_set_chat_title": _cb_set_chat_title,
    "tg_copy_message": _cb_copy_message,
    "tg_send_animation": _cb_send_animation,
    "tg_send_video_note": _cb_send_video_note,
    "tg_send_venue": _cb_send_venue,
    "tg_create_forum_topic": _cb_create_forum_topic,
    "tg_close_forum_topic": _cb_close_forum_topic,
    "tg_get_sticker_set": _cb_get_sticker_set,
    "tg_approve_join": _cb_approve_join,
    "tg_export_link": _cb_export_link,
    "tg_set_chat_photo": _cb_set_chat_photo,
    "tg_send_sticker": _cb_send_sticker,
    "tg_send_contact": _cb_send_contact,
    "tg_send_dice": _cb_send_dice,
    "tg_edit_message": _cb_edit_message,
}


async def _send_binary_media(mtype: str, media: dict, message: types.Message, kw: dict) -> None:
    data = media.get("data", b"")
    raw_caption = media.get("caption") or ""
    formatted_caption = format_telegram_html(raw_caption) if raw_caption else ""
    use_html_caption = bool(formatted_caption and len(formatted_caption) <= 1024)
    caption = formatted_caption if use_html_caption else _clean_plain_reply(raw_caption)[:1024]
    cap_kw = {**kw, "parse_mode": "HTML"} if use_html_caption else kw
    filename = media.get("filename") or "file"

    method_name, media_field = _BINARY_SENDERS.get(mtype, ("send_document", "document"))
    send_fn = getattr(message.bot, method_name)
    buf = BufferedInputFile(data, filename=filename)
    try:
        await safe_send(send_fn, chat_id=message.chat.id, caption=caption, **{media_field: buf, **cap_kw})
    except Exception as cap_err:
        if not use_html_caption:
            raise
        logger.warning("HTML caption failed for %s, retrying plain: %s", mtype, cap_err)
        plain_cap = _clean_plain_reply(raw_caption)[:1024]
        buf_retry = BufferedInputFile(data, filename=filename)
        await safe_send(send_fn, chat_id=message.chat.id, caption=plain_cap, **{media_field: buf_retry, **kw})


async def send_agent_callback(media: dict, /, *, message: types.Message, reply_kwargs: dict) -> None:
    """Dispatch a single agent `media` payload to the appropriate Telegram action."""
    mtype = media.get("type", "document")
    kw = {"reply_to_message_id": message.message_id, **reply_kwargs}
    if not await _check_admin_permission(mtype, message, kw):
        return

    handler = _DISPATCH.get(mtype)
    if handler is not None:
        try:
            await handler(media, message, reply_kwargs, kw)
        except Exception as exc:
            logger.warning("%s failed: %s", mtype, exc)
        return

    await _send_binary_media(mtype, media, message, kw)
