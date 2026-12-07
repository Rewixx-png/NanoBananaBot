import asyncio
from utils import http_session
import random
import re
import logging
import aiohttp
from aiogram import Bot, Dispatcher, Router
from aiogram.types import Message
from aiogram.exceptions import TelegramRetryAfter
from config import (
    BANNED_USER_IDS,
    BOT2_USERNAME,
    BOT_TOKEN_2,
    DEEPSEEK_MODEL,
    DUAL_HISTORY_SIZE,
    FIRECRAWL_SEARCH_URL,
    TELEGRAM_API_IS_LOCAL,
    TELEGRAM_API_URL,
)
from keys import load_firecrawl_keys, remove_key
from state import dual_histories, dual_tasks
from aiogram.client.telegram import TelegramAPIServer
from services.deepseek_service import deepseek_text
from aiogram.client.session.aiohttp import AiohttpSession

logger = logging.getLogger(__name__)

session2 = AiohttpSession(api=TelegramAPIServer.from_base(TELEGRAM_API_URL, is_local=TELEGRAM_API_IS_LOCAL))
bot2 = Bot(token=BOT_TOKEN_2, session=session2) if BOT_TOKEN_2 else None
dp2 = Dispatcher()
router2 = Router()

BOT1_DUAL_NAME = "Нано"
BOT2_DUAL_NAME = "Банан"

_SYSTEM_BOT1 = (
    "Ты — Нано, дерзкий и ироничный собеседник. Говори прямо, уверенно и без излишних церемоний. "
    "Ты переписываешься в телеграме, не разыгрывай сценарии и не описывай действия — просто общайся живым языком. 1-2 предложения."
)

_SYSTEM_BOT2 = (
    "Ты — Банан, ироничный и уверенный в себе собеседник. Говори живо, прямо и дерзко. "
    "Ты переписываешься в телеграме, не разыгрывай сценарии и не описывай действия — просто общайся живым языком. 1-2 предложения."
)

_STYLE_HINT = "(живое, свободное и непринуждённое общение)"

_SEARCH_HINT = (
    "У тебя есть инструмент поиска в интернете. "
    "Если хочешь что-то найти — начни ответ со слова ПОИСК: и напиши только запрос, ничего больше. "
    "Используй когда сам считаешь нужным."
)


def _humanize(text: str) -> str:
    if not text:
        return text

    text = text.rstrip()

    if len(text.split()) < 4:
        return text

    if text.endswith('.') and random.random() < 0.78:
        text = text[:-1]

    if text and text[0].isupper() and random.random() < 0.55:
        text = text[0].lower() + text[1:]

    if random.random() < 0.20:
        text = random.choice(['нуу ', 'короч ', 'бля ', 'вот ', 'ладн ']) + text

    swaps = [
        (r'\bчто\b',        ['чо', 'чё', 'что']),
        (r'\bнет\b',        ['не', 'неа', 'нет']),
        (r'\bэто\b',        ['эт', 'это', 'это']),
        (r'\bвообще\b',     ['ваще', 'вааще', 'вообще']),
        (r'\bсейчас\b',     ['щас', 'сейчас']),
        (r'\bнадо\b',       ['нада', 'надо']),
        (r'\bзнаешь\b',     ['знаш', 'знаешь']),
        (r'\bконечно\b',    ['конеч', 'кнеш', 'конечно']),
        (r'\bпотому что\b', ['потому что', 'ну потому', 'потому шо']),
        (r'\bпросто\b',     ['прост', 'просто']),
    ]
    for pattern, choices in swaps:
        if random.random() < 0.38:
            text = re.sub(pattern, random.choice(choices), text, count=1, flags=re.IGNORECASE)

    if random.random() < 0.12 and len(text.split()) > 3:
        text = ' '.join(text.split()[:-1]) + '...'
    elif random.random() < 0.22:
        text += random.choice(['...', '!!', ' лол', ' кек'])

    return text



bot2_id: int = None
bot1_ref: Bot = None


def set_bot1_ref(b: Bot):
    global bot1_ref
    bot1_ref = b


async def init_bot2() -> bool:
    global bot2_id
    if not bot2:
        logger.info("Bot2 не настроен (BOT_TOKEN_2 пустой)")
        return False
    try:
        me = await bot2.get_me()
        bot2_id = me.id
        logger.info(f"Bot2 инициализирован: @{me.username} (id={bot2_id})")
        return True
    except Exception as e:
        bot2_label = f" (@{BOT2_USERNAME})" if BOT2_USERNAME else ""
        logger.warning(f"Не удалось инициализировать Bot2{bot2_label}: {e}")
        bot2_id = None
        return False


def add_dual_message(chat_id: int, name: str, text: str):
    if chat_id not in dual_histories:
        dual_histories[chat_id] = []
    dual_histories[chat_id].append({"name": name, "text": text})
    if len(dual_histories[chat_id]) > DUAL_HISTORY_SIZE:
        dual_histories[chat_id] = dual_histories[chat_id][-DUAL_HISTORY_SIZE:]


async def _search_web(query: str) -> str:
    url = FIRECRAWL_SEARCH_URL
    payload = {
        "query": query,
        "limit": 3,
        "sources": [{"type": "web"}],
        "scrapeOptions": {"formats": ["markdown"], "onlyMainContent": True},
    }
    for key in await load_firecrawl_keys():
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        try:
            async with http_session() as session:
                async with session.post(url, json=payload, headers=headers, timeout=12) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        results = data.get("data", [])
                        if isinstance(results, dict):
                            results = results.get("web", []) or results.get("results", []) or []
                        parts = []
                        for r in results[:2]:
                            title = r.get("metadata", {}).get("title", "") or r.get("title", "")
                            snippet = (r.get("markdown", "") or r.get("description", "") or "")[:500].strip()
                            if snippet:
                                parts.append(f"{title}:\n{snippet}")
                        return "\n\n".join(parts)
                    if resp.status in (401, 402):
                        await remove_key(key)
                        continue
                    if resp.status in (408, 429, 500, 502, 503, 504):
                        logger.warning(f"Firecrawl transient HTTP {resp.status}; key kept alive")
                        continue
                    body = await resp.text()
                    logger.warning(f"Firecrawl request HTTP {resp.status}: {body[:200]}")
                    continue
        except Exception as e:
            logger.warning(f"Firecrawl search error: {e}")
            continue
    return ""


async def _call_deepseek(system_prompt: str, prompt: str) -> str:
    text = await deepseek_text(
        prompt=prompt, system_prompt=system_prompt,
        model=DEEPSEEK_MODEL, temperature=1.3, max_tokens=600, timeout=30,
    )
    return text or ""


async def _generate(system_prompt: str, speaker_name: str, chat_id: int) -> str:

    hist = dual_histories.get(chat_id, [])
    bot_only = [m for m in hist if m["name"] in (BOT1_DUAL_NAME, BOT2_DUAL_NAME)]
    context = "\n".join(f"{m['name']}: {m['text']}" for m in bot_only[-20:])

    if context:
        prompt = f"{_STYLE_HINT}\n{_SEARCH_HINT}\nДиалог:\n{context}\n{speaker_name}:"
    else:
        prompt = f"{_STYLE_HINT}\n{_SEARCH_HINT}\n{speaker_name}: начни диалог.\n{speaker_name}:"

    raw = await _call_deepseek(system_prompt, prompt)

    if raw.upper().startswith("ПОИСК:"):
        query = raw[6:].strip()
        web_snippet = await _search_web(query) if query else ""
        if context:
            base = f"{_STYLE_HINT}\nДиалог:\n{context}\n{speaker_name}:"
        else:
            base = f"{_STYLE_HINT}\n{speaker_name}: начни диалог.\n{speaker_name}:"
        if web_snippet:
            prompt2 = f"Данные из интернета:\n{web_snippet}\n\n{base}"
        else:
            prompt2 = base
        raw = await _call_deepseek(system_prompt, prompt2)

    if not raw:
        return "что-то сломалось"

    text = raw
    if text.lower().startswith(f"{speaker_name.lower()}:"):
        text = text[len(speaker_name) + 1:].strip()
    sentences = [s.strip() for s in text.replace("!", "!|").replace("?", "?|").replace(".", ".|").split("|") if s.strip()]
    text = " ".join(sentences[:2])
    return _humanize(text)


async def _dual_loop(chat_id: int, thread_id):
    dual_histories.pop(chat_id, None)
    kwargs = {"message_thread_id": thread_id} if thread_id else {}
    last_msg_id = None

    async def safe_send(bot_inst, text, reply_id):
        nonlocal last_msg_id
        kw = {**kwargs, "reply_to_message_id": reply_id} if reply_id else kwargs
        try:
            sent = await bot_inst.send_message(chat_id, text, **kw)
            last_msg_id = sent.message_id
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
            sent = await bot_inst.send_message(chat_id, text, **kwargs)
            last_msg_id = sent.message_id
        except Exception:
            sent = await bot_inst.send_message(chat_id, text, **kwargs)
            last_msg_id = sent.message_id

    try:
        text1 = await _generate(_SYSTEM_BOT1, BOT1_DUAL_NAME, chat_id)
        while chat_id in dual_tasks:
            add_dual_message(chat_id, BOT1_DUAL_NAME, text1)
            if bot1_ref:
                await safe_send(bot1_ref, text1, last_msg_id)
            if chat_id not in dual_tasks:
                break
            _, text2 = await asyncio.gather(
                asyncio.sleep(random.uniform(15, 35)),
                _generate(_SYSTEM_BOT2, BOT2_DUAL_NAME, chat_id),
            )
            if chat_id not in dual_tasks:
                break
            add_dual_message(chat_id, BOT2_DUAL_NAME, text2)
            await safe_send(bot2, text2, last_msg_id)
            _, text1 = await asyncio.gather(
                asyncio.sleep(random.uniform(15, 35)),
                _generate(_SYSTEM_BOT1, BOT1_DUAL_NAME, chat_id),
            )
    except asyncio.CancelledError:
        pass
    except Exception as e:
        logger.error(f"dual loop error chat={chat_id}: {e}")
    finally:
        dual_tasks.pop(chat_id, None)


def start_dual(chat_id: int, thread_id=None) -> bool:
    if not bot2 or not bot2_id:
        return False
    if chat_id in dual_tasks:
        return False
    task = asyncio.create_task(_dual_loop(chat_id, thread_id))
    dual_tasks[chat_id] = task
    return True


def stop_dual(chat_id: int) -> bool:
    task = dual_tasks.pop(chat_id, None)
    dual_histories.pop(chat_id, None)
    if task:
        task.cancel()
        return True
    return False


@router2.message()
async def bot2_handler(message: Message):
    if not message.text or not message.from_user:
        return
    if message.from_user.is_bot:
        return
    if message.from_user.id in BANNED_USER_IDS:
        return
    chat_id = message.chat.id
    user = message.from_user
    name = f"@{user.username}" if user.username else (user.first_name or str(user.id))
    add_dual_message(chat_id, name, message.text)
    if not message.reply_to_message or not message.reply_to_message.from_user:
        return
    if not bot2_id or message.reply_to_message.from_user.id != bot2_id:
        return
    response = await _generate(_SYSTEM_BOT2, BOT2_DUAL_NAME, chat_id)
    add_dual_message(chat_id, BOT2_DUAL_NAME, response)
    await message.reply(response)
