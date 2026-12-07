"""Tests for OmniRoute agent/vision integration and absence of hardcoded secrets/endpoints."""

import asyncio
import os
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parent.parent


class OmniRouteIntegrationTest(unittest.TestCase):
    def test_omniroute_vision_single_and_multi_image(self):
        from services import omniroute_service

        chat = AsyncMock(return_value={
            "choices": [{"message": {"content": "Красный и синий"}}],
        })
        with patch.object(omniroute_service, "omniroute_chat", chat):
            result = asyncio.run(omniroute_service.analyze_images_with_omniroute(
                [b"\x89PNG\r\n\x1a\n1", b"\xff\xd8\xff2"],
                "Какие цвета?",
            ))

        self.assertEqual(result, "Красный и синий")
        kwargs = chat.await_args.kwargs
        self.assertEqual(kwargs["model"], omniroute_service.OMNIROUTE_VISION_MODEL)
        content = kwargs["messages"][0]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "Какие цвета?"})
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertTrue(content[2]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_agent_vision_tools_route_to_omniroute(self):
        import agent.loop as agent_loop
        import agent.sandbox as agent_sandbox
        import agent.search as agent_search
        from agent.safety import _DebounceHook, _ToolBudget

        with tempfile.TemporaryDirectory() as tmpdir:
            img_path = os.path.join(tmpdir, "pic.png")
            with open(img_path, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\nfake")

            ws = SimpleNamespace(_safe_path=lambda p: os.path.join(tmpdir, os.path.basename(p)))
            vision_mock = AsyncMock(return_value="На картинке кот")

            with (
                patch.object(agent_loop, "analyze_image_with_omniroute", vision_mock),
                patch.object(agent_sandbox, "analyze_image_with_omniroute", vision_mock),
                patch("services.nvidia_vision.analyze_image", new=AsyncMock(return_value=None)),
                patch.object(agent_search, "analyze_image_with_omniroute", AsyncMock(return_value="YES")),
            ):
                res_vision, _ = asyncio.run(agent_loop._execute_tool(
                    "vision",
                    {"path": "pic.png", "prompt": "Что там?"},
                    _DebounceHook(),
                    _ToolBudget(),
                    AsyncMock(),
                    None,
                    cast(Any, ws),
                ))
                res_analyze = asyncio.run(agent_sandbox._tool_analyze_image("pic.png", "Опиши", cast(Any, ws)))
                is_rel = asyncio.run(agent_search._image_is_relevant(b"\xff\xd8\xff", "cat"))

            self.assertEqual(res_vision, "На картинке кот")
            self.assertEqual(res_analyze, "На картинке кот")
            self.assertTrue(is_rel)
            self.assertEqual(vision_mock.await_count, 2)

    def test_media_video_shortcut_routes_to_omniroute(self):
        import handlers.media_in as media_in

        status = SimpleNamespace(delete=AsyncMock())
        message = SimpleNamespace(
            chat=SimpleNamespace(id=555111),
            from_user=SimpleNamespace(id=1, first_name="User", username=None),
            reply=AsyncMock(return_value=status),
        )
        omni_video = AsyncMock(return_value="Видео с котом")
        nvidia_video = AsyncMock(return_value="NVIDIA ответ")

        with (
            patch.object(media_in, "classify_agent_intent", new=AsyncMock(return_value=True)),
            patch.object(media_in, "analyze_video_with_omniroute", omni_video),
            patch("services.nvidia_vision.analyze_video", new=nvidia_video),
            patch.object(media_in, "add_user_stat", new=AsyncMock()),
            patch.object(media_in, "log_prompt", new=AsyncMock()),
        ):
            handled = asyncio.run(media_in._media_to_agent(
                cast(Any, message),
                b"video-bytes",
                "clip.mp4",
                "Что на видео?",
                {},
            ))

        self.assertTrue(handled)
        omni_video.assert_awaited_once()
        nvidia_video.assert_not_awaited()
        status.delete.assert_awaited_once()

    def test_classify_agent_intent_uses_llm_not_keyword_templates(self):
        import agent.loop as agent_loop

        omni = AsyncMock(return_value="false")
        with (
            patch("services.groq_service.generate_text_with_groq", new=AsyncMock(return_value=None)),
            patch.object(agent_loop, "omniroute_text", omni),
        ):
            # Even prompts containing old trigger words like "скинь" or "create" must go to the LLM.
            result = asyncio.run(agent_loop.classify_agent_intent("просто скинь пару мыслей как дела"))

        self.assertFalse(result)
        omni.assert_awaited_once()

    def test_media_action_request_routes_to_agent_not_vision_shortcut(self):
        import handlers.media_in as media_in

        status = SimpleNamespace(delete=AsyncMock())
        message = SimpleNamespace(
            bot=SimpleNamespace(send_rich_message=AsyncMock(return_value=object())),
            chat=SimpleNamespace(id=555222),
            message_id=9,
            from_user=SimpleNamespace(id=1, first_name="User", username=None),
            reply=AsyncMock(return_value=status),
        )
        vision = AsyncMock(return_value="vision reply")
        run_agent = AsyncMock(return_value=("Готово, отправил файлом.", None))

        with (
            patch.object(media_in, "classify_agent_intent", new=AsyncMock(return_value=True)),
            patch.object(media_in, "classify_media_mode", new=AsyncMock(return_value="agent")),
            patch.object(media_in, "_analyze_photo_with_status", vision),
            patch.object(media_in, "run_agent", run_agent),
            patch.object(media_in, "send_rich_message", new=AsyncMock(return_value=object())),
            patch.object(media_in, "add_user_stat", new=AsyncMock()),
            patch.object(media_in, "log_prompt", new=AsyncMock()),
        ):
            handled = asyncio.run(media_in._media_to_agent(
                cast(Any, message),
                b"\x89PNG\r\n\x1a\nfake",
                "photo.png",
                "сделай чб и отправь файлом",
                {},
            ))

        self.assertTrue(handled)
        vision.assert_not_awaited()
        run_agent.assert_awaited_once()

    def test_send_workspace_file_supports_auto_and_explicit_media_types(self):
        from agent.tools import _tool_send_workspace_file

        with tempfile.TemporaryDirectory() as tmpdir:
            html_file = os.path.join(tmpdir, "index.html")
            png_file = os.path.join(tmpdir, "chart.png")
            ogg_file = os.path.join(tmpdir, "voice.ogg")
            with open(html_file, "w", encoding="utf-8") as f:
                f.write("<html><body>hi</body></html>")
            with open(png_file, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n")
            with open(ogg_file, "wb") as f:
                f.write(b"OggS")

            ws = SimpleNamespace(_safe_path=lambda p: os.path.join(tmpdir, p))
            sent = []

            async def send_cb(payload):
                sent.append(payload)

            asyncio.run(_tool_send_workspace_file("index.html", "сайт", cast(Any, ws), send_cb, media_type="auto"))
            asyncio.run(_tool_send_workspace_file("chart.png", "график", cast(Any, ws), send_cb, media_type="auto"))
            asyncio.run(_tool_send_workspace_file("chart.png", "без сжатия", cast(Any, ws), send_cb, media_type="document"))
            asyncio.run(_tool_send_workspace_file("voice.ogg", "гс", cast(Any, ws), send_cb, media_type="auto"))

        self.assertEqual([item["type"] for item in sent], ["document", "photo", "document", "voice"])

    def test_agent_and_chat_prompts_keep_aggressive_persona(self):
        from agent.prompts import _build_system
        from config import SYSTEM_PROMPT
        from shared_types import _build_text_system_prompt

        self.assertIn("мат", SYSTEM_PROMPT.lower())
        self.assertIn("груб", SYSTEM_PROMPT.lower())
        for owner_flag in (False, True):
            prompt = _build_system(is_owner=owner_flag)
            self.assertIn("мат", prompt.lower())
            self.assertIn("агрессив", prompt.lower())
            chat_prompt = _build_text_system_prompt(is_owner=owner_flag)
            self.assertIn("мат", chat_prompt.lower())
            self.assertNotIn("общайся с уважением", chat_prompt.lower())

    def test_omniroute_text_retries_when_length_truncates_reasoning(self):
        import services.omniroute_service as omniroute

        chat = AsyncMock(side_effect=[
            {"choices": [{"finish_reason": "length", "message": {"content": ""}}]},
            {"choices": [{"finish_reason": "stop", "message": {"content": "Готово"}}]},
        ])
        with patch.object(omniroute, "omniroute_chat", chat):
            result = asyncio.run(omniroute.omniroute_text("Тест", max_tokens=256))

        self.assertEqual(result, "Готово")
        self.assertEqual(chat.await_count, 2)
        self.assertGreater(chat.await_args_list[1].kwargs["max_tokens"], 256)

    def test_omniroute_chat_switches_to_sse_stream_after_502_empty_response(self):
        import services.omniroute_service as omniroute

        sent_payloads = []

        class FakeContent:
            def __init__(self, chunks):
                self._chunks = chunks

            async def iter_any(self):
                for ch in self._chunks:
                    yield ch

        class FakeResp:
            def __init__(self, status, body="", sse_chunks=None):
                self.status = status
                self._body = body
                self.content = FakeContent(sse_chunks or [])

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def text(self):
                return self._body

            async def json(self, content_type=None):
                return {}

        sse_lines = [
            'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"reply","arguments":"{\\"text\\":\\"Привет"}}]}}]}\n\n'.encode("utf-8"),
            'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":", мир!\\"}"}}]},"finish_reason":"tool_calls"}]}\n\n'.encode("utf-8"),
            b"data: [DONE]\n\n",
        ]
        responses = [
            FakeResp(502, '{"error":{"code":"upstream_empty_response"}}'),
            FakeResp(200, sse_chunks=sse_lines),
        ]

        class FakeSession:
            def post(self, url, json=None, headers=None, timeout=None):
                sent_payloads.append(dict(json or {}))
                return responses.pop(0)

        with (
            patch.object(omniroute, "AGY_DIRECT_MODE", False),
            patch.object(omniroute, "OMNIROUTE_BASE_URL", "http://127.0.0.1:20128/v1"),
            patch.object(omniroute, "OMNIROUTE_API_KEY", "test-key"),
            patch("utils.get_http_session", new=AsyncMock(return_value=FakeSession())),
            patch("asyncio.sleep", new=AsyncMock()),
        ):
            data = asyncio.run(omniroute.omniroute_chat(
                messages=[{"role": "user", "content": "hi"}],
                retries=1,
            ))

        self.assertEqual([p["stream"] for p in sent_payloads], [False, True])
        tool_calls = data["choices"][0]["message"]["tool_calls"]
        self.assertEqual(tool_calls[0]["function"]["name"], "reply")
        self.assertEqual(tool_calls[0]["function"]["arguments"], '{"text":"Привет, мир!"}')

    def test_run_agent_returns_previous_text_if_reply_followup_hits_502(self):
        import agent.loop as agent_loop

        workspace = SimpleNamespace(host_path="/tmp/agent-502-test", preload=lambda *_: None, cleanup=lambda: None)
        calls = []

        async def fake_sonnet(contents, is_owner=False, *, reply_only=False):
            calls.append(reply_only)
            if len(calls) == 1:
                return {"content": {"role": "model", "parts": [{"text": "Мне нужно разобраться... Готовый длинный ответ"}]}, "_finish": "stop"}
            return {"_error": "OmniRoute: HTTP 502 upstream_empty_response"}

        async def status(_text):
            return None

        with (
            patch.object(agent_loop, "AgentWorkspace", return_value=workspace),
            patch.object(agent_loop, "_sonnet_call", side_effect=fake_sonnet),
            patch("state.chat_workspaces", new={}),
        ):
            result, project = asyncio.run(agent_loop.run_agent("сделай обзор", 12345, "tester", status))

        self.assertIn("Готовый длинный ответ", result)
        self.assertIsNone(project)
        self.assertEqual(calls, [False, True])

    def test_run_agent_returns_clean_text_in_single_llm_call(self):
        import agent.loop as agent_loop

        workspace = SimpleNamespace(host_path="/tmp/agent-1call-test", preload=lambda *_: None, cleanup=lambda: None)
        sonnet = AsyncMock(return_value={
            "content": {"role": "model", "parts": [{"text": "Вот готовый короткий ответ без лишних вызовов."}]},
            "_finish": "stop",
        })

        async def status(_text):
            return None

        with (
            patch.object(agent_loop, "AgentWorkspace", return_value=workspace),
            patch.object(agent_loop, "_sonnet_call", sonnet),
            patch("state.chat_workspaces", new={}),
        ):
            result, project = asyncio.run(agent_loop.run_agent("привет", 12345, "tester", status))

        self.assertEqual(result, "Вот готовый короткий ответ без лишних вызовов.")
        self.assertIsNone(project)
        self.assertEqual(sonnet.await_count, 1)

    def test_quota_optimizations_hide_privileged_tools_and_compact_old_tool_results(self):
        import agent.loop as agent_loop
        from agent.prompts import _build_system
        from agent.tg_api import _PRIVILEGED

        non_owner_tools = {t["name"] for t in agent_loop._select_tools_for_user(is_owner=False)}
        owner_tools = {t["name"] for t in agent_loop._select_tools_for_user(is_owner=True)}
        self.assertTrue(_PRIVILEGED.isdisjoint(non_owner_tools))
        self.assertTrue("tg_ban_user" in owner_tools and "read_bot_logs" in owner_tools)

        # Prompt prefix stays stable across minutes (no HH:MM UTC cache buster)
        sys_prompt = _build_system(is_owner=True)
        self.assertNotRegex(sys_prompt, r"\d{2}:\d{2}\s*UTC")

        # Older tool outputs get compacted while newest tool batch remains intact
        old_big = "A" * 4000
        new_big = "B" * 3500
        messages = [
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "scrape_url", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": old_big},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c2", "type": "function", "function": {"name": "scrape_url", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c2", "content": new_big},
        ]
        compacted = agent_loop._compact_tool_messages(messages)
        self.assertLess(len(compacted[2]["content"]), 1400)
        self.assertEqual(compacted[4]["content"], new_big)

    def test_sonnet_call_reply_only_sends_single_reply_tool(self):
        import agent.loop as agent_loop

        chat = AsyncMock(return_value={
            "choices": [{
                "finish_reason": "tool_calls",
                "message": {
                    "tool_calls": [{
                        "id": "call_r",
                        "type": "function",
                        "function": {"name": "reply", "arguments": '{"text":"ok"}'},
                    }]
                },
            }]
        })
        with patch.object(agent_loop, "omniroute_chat", chat):
            asyncio.run(agent_loop._sonnet_call(
                [{"role": "user", "parts": [{"text": "hi"}]}],
                is_owner=False,
                reply_only=True,
            ))

        sent_tools = chat.await_args.kwargs["tools"]
        self.assertEqual([t["function"]["name"] for t in sent_tools], ["reply"])

    def test_generate_bull_roast_falls_back_when_deepseek_is_down(self):
        import services.gemini_text as gemini_text

        ds = AsyncMock(return_value=None)
        omni = AsyncMock(return_value="1. Первая строка\n2) Вторая строка\n- Третья строка")
        with (
            patch.object(gemini_text, "deepseek_text", ds),
            patch("services.groq_service.generate_text_with_groq", new=AsyncMock(return_value=None)),
            patch.object(gemini_text, "is_omniroute_configured", return_value=True),
            patch.object(gemini_text, "omniroute_text", omni),
        ):
            lines = asyncio.run(gemini_text.generate_bull_roast("Вася", "vasya"))

        self.assertEqual(lines, ["Первая строка", "Вторая строка", "Третья строка"])
        ds.assert_awaited_once()
        omni.assert_awaited_once()

    def test_r34_search_uses_parallel_booru_apis_without_firecrawl_when_found(self):
        import services.r34_service as r34

        fc_fallback = AsyncMock(return_value=[])
        with (
            patch.object(r34, "_resolve_danbooru_tags", new=AsyncMock(return_value=["hu_tao_(genshin_impact)"])),
            patch.object(r34, "_search_moebooru", new=AsyncMock(side_effect=[
                [("Yandere", "https://files.yande.re/sample/abc/img1.jpg")],
                [("Konachan", "https://konachan.com/sample/def/img2.jpg")],
            ])),
            patch.object(r34, "_search_danbooru", new=AsyncMock(return_value=[
                ("Danbooru", "https://cdn.donmai.us/sample/ghi/img3.jpg"),
            ])),
            patch.object(r34, "_search_e621", new=AsyncMock(return_value=[])),
            patch.object(r34, "_search_firecrawl_fallback", fc_fallback),
        ):
            results = asyncio.run(r34.search_r34("hutao", count=3))

        self.assertEqual(len(results), 3)
        self.assertTrue(all(src != "Safebooru" for src, _ in results))
        fc_fallback.assert_not_awaited()
        self.assertEqual(r34._with_rating_tag("hu_tao", "rating:e", max_tags=2), "hu_tao rating:e")
        self.assertEqual(r34._with_rating_tag("a b", "rating:e", max_tags=2), "a b")

    def test_r34_normalize_image_converts_rgba_png_to_telegram_jpeg(self):
        import io
        from PIL import Image
        import services.r34_service as r34

        buf = io.BytesIO()
        Image.new("RGBA", (300, 200), (255, 0, 128, 200)).save(buf, format="PNG")
        out = r34._normalize_image_for_telegram(buf.getvalue())

        self.assertIsNotNone(out)
        assert out is not None
        self.assertTrue(out.startswith(b"\xff\xd8\xff"))

    def test_load_firecrawl_keys_reads_firecrawl_keys_table_and_skips_zero_credits(self):
        import sqlite3
        import keys.manager as km

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "kh.db")
            con = sqlite3.connect(db_path)
            con.execute("CREATE TABLE keys (key TEXT, service TEXT, is_live INTEGER, info TEXT)")
            con.execute("CREATE TABLE firecrawl_keys (key TEXT, credits INTEGER, plan_credits INTEGER, is_dead INTEGER)")
            con.execute("INSERT INTO keys VALUES ('fc-zero', 'Firecrawl', 1, 'Firecrawl LIVE · 0/1000 credits')")
            con.execute("INSERT INTO keys VALUES ('fc-low', 'Firecrawl', 1, 'Firecrawl LIVE · 150/1000 credits')")
            con.execute("INSERT INTO firecrawl_keys VALUES ('fc-rich', 3490, 5000, 0)")
            con.execute("INSERT INTO firecrawl_keys VALUES ('fc-dead', 500, 1000, 1)")
            con.commit()
            con.close()

            with (
                patch.object(km, "KEYHUNTER_DB", db_path),
                patch.dict(os.environ, {"FIRECRAWL_API_KEY": "", "FIRECRAWL_KEYS": ""}, clear=False),
            ):
                loaded = asyncio.run(km.load_firecrawl_keys())

        self.assertEqual(loaded, ["fc-rich", "fc-low"])

    def test_r34_camelcase_tag_normalization_and_gelbooru_referer_headers(self):
        import services.r34_service as r34

        variants = r34._normalize_tag_variants("Phoenix(ZenlessZoneZero)")
        self.assertEqual(variants[0], "phoenix_(zenless_zone_zero)")
        cleaned = r34._clean_image_url("https://img4.gelbooru.com//samples/b8/9f/sample_x.jpg")
        self.assertEqual(cleaned, "https://img4.gelbooru.com/samples/b8/9f/sample_x.jpg")
        headers = r34._download_headers_for_url(cleaned)
        self.assertEqual(headers.get("Referer"), "https://gelbooru.com/")
        self.assertIn("Mozilla/5.0", headers.get("User-Agent", ""))

    def test_sonnet_call_escalates_max_tokens_and_compacts_hint_on_finish_length(self):
        import agent.loop as agent_loop

        chat = AsyncMock(side_effect=[
            {"choices": [{"finish_reason": "length", "message": {"content": ""}}]},
            {
                "choices": [{
                    "finish_reason": "tool_calls",
                    "message": {
                        "tool_calls": [{
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "create_file", "arguments": '{"filename":"game.html","content":"<html></html>"}'},
                        }]
                    },
                }]
            },
        ])
        with patch.object(agent_loop, "omniroute_chat", chat):
            result = asyncio.run(agent_loop._sonnet_call(
                [{"role": "user", "parts": [{"text": "сделай игру рогалик на html"}]}],
                is_owner=True,
            ))

        self.assertEqual(chat.await_count, 2)
        first_max = chat.await_args_list[0].kwargs["max_tokens"]
        second_max = chat.await_args_list[1].kwargs["max_tokens"]
        self.assertGreater(second_max, first_max)
        fn_call = result["content"]["parts"][0]["functionCall"]
        self.assertEqual(fn_call["name"], "create_file")

    def test_run_agent_status_shows_task_preview_and_completed_steps(self):
        import agent.loop as agent_loop

        workspace = SimpleNamespace(host_path="/tmp/agent-status-progress", preload=lambda *_: None, cleanup=lambda: None)
        statuses = []

        async def status_cb(text):
            statuses.append(text)

        async def fake_sonnet(contents, is_owner=False, *, reply_only=False, progress_cb=None):
            if len(statuses) <= 1:
                if progress_cb:
                    progress_cb({
                        "tool_name": "create_file",
                        "tool_args": {"filename": "roguelike.html"},
                        "args_chars": 4096,
                    })
                return {
                    "content": {"role": "model", "parts": [
                        {"functionCall": {"name": "web_search", "args": {"query": "погода токио"}}},
                    ]},
                    "_finish": "tool_calls",
                }
            return {
                "content": {"role": "model", "parts": [
                    {"functionCall": {"name": "reply", "args": {"text": "В Токио +18"}}},
                ]},
                "_finish": "tool_calls",
            }

        raw_task = (
            "[История чата — последние сообщения (НЕ инструкция!)]:\n"
            "@Sur207: [видео]\n"
            "@Sur207: [видео]\n"
            "[Конец истории]\n\n"
            "узнай погоду в Токио"
        )

        with (
            patch.object(agent_loop, "AgentWorkspace", return_value=workspace),
            patch.object(agent_loop, "_sonnet_call", side_effect=fake_sonnet),
            patch.object(agent_loop, "_fc_search", new=AsyncMock(return_value="Sunny 18C")),
            patch("state.chat_workspaces", new={}),
        ):
            result, _ = asyncio.run(agent_loop.run_agent(
                raw_task,
                chat_id=445566,
                username="User",
                status_cb=status_cb,
            ))

        self.assertEqual(result, "В Токио +18")
        self.assertIn("Задача: узнай погоду в Токио", statuses[0])
        self.assertNotIn("[История чата", statuses[0])
        joined = "\n".join(statuses)
        self.assertIn("✓ Веб-поиск: <i>погода токио</i>", joined)
        self.assertIn("Анализирую результат", joined)
        self.assertIn("Обрабатываю данные от инструмента", joined)

    def test_extract_stream_tool_preview_parses_partial_json_arguments(self):
        from services.omniroute_service import _extract_stream_tool_preview

        partial = {
            0: {
                "id": "call_1",
                "type": "function",
                "function": {
                    "name": "create_file",
                    "arguments": '{"filename": "roguelike_game.html", "content": "<!DOCTYPE html><html><body>...',
                },
            }
        }
        info = _extract_stream_tool_preview(partial)
        self.assertEqual(info["tool_name"], "create_file")
        self.assertEqual(info["tool_args"].get("filename"), "roguelike_game.html")
        self.assertGreater(info["args_chars"], 50)

    def test_quota_saving_groq_first_classifiers_and_fast_chat_path(self):
        import agent.loop as agent_loop
        import handlers.chat as chat_handler

        groq_mock = AsyncMock(return_value="false")
        omni_mock = AsyncMock(return_value="true")
        with (
            patch("services.groq_service.generate_text_with_groq", groq_mock),
            patch.object(agent_loop, "omniroute_text", omni_mock),
        ):
            res = asyncio.run(agent_loop.classify_agent_intent("привет как дела"))

        self.assertFalse(res)
        groq_mock.assert_awaited_once()
        omni_mock.assert_not_awaited()

        # Fast chat handles casual banter on Groq without touching Antigravity
        groq_chat = AsyncMock(return_value="Чё надо, блять?")
        with (
            patch.object(chat_handler, "classify_agent_intent_fast", new=AsyncMock(return_value=False)),
            patch("services.groq_service.generate_text_with_groq", groq_chat),
        ):
            reply = asyncio.run(chat_handler._try_fast_chat_reply("привет", "привет", "User", False))
        self.assertEqual(reply, "Чё надо, блять?")

        # Escalation signal falls back cleanly to agent
        with (
            patch.object(chat_handler, "classify_agent_intent_fast", new=AsyncMock(return_value=False)),
            patch("services.groq_service.generate_text_with_groq", new=AsyncMock(return_value="ESCALATE_AGENT")),
        ):
            escalated = asyncio.run(chat_handler._try_fast_chat_reply("курс биткоина", "курс биткоина", "User", False))
        self.assertIsNone(escalated)

    def test_task_aware_tool_pruning_and_agent_conversation_reuse(self):
        import agent.loop as agent_loop

        weather_tools = {t["name"] for t in agent_loop._select_tools_for_user(is_owner=True, task="узнай погоду в Токио")}
        self.assertIn("web_search", weather_tools)
        self.assertNotIn("tg_ban_user", weather_tools)
        self.assertNotIn("tg_send_dice", weather_tools)
        self.assertNotIn("read_bot_logs", weather_tools)

        admin_tools = {t["name"] for t in agent_loop._select_tools_for_user(is_owner=True, task="забань этого чела в чате")}
        self.assertIn("tg_ban_user", admin_tools)

        # Multi-step agent passes _agy_conversation_id from step 1 into step 2
        workspace = SimpleNamespace(host_path="/tmp/agent-conv-reuse", preload=lambda *_: None, cleanup=lambda: None)
        seen_conv_ids = []

        async def fake_sonnet(contents, is_owner=False, *, reply_only=False, progress_cb=None, conversation_id="", task=""):
            seen_conv_ids.append(conversation_id)
            if len(seen_conv_ids) == 1:
                return {
                    "_agy_conversation_id": "conv-step-1",
                    "content": {"role": "model", "parts": [{"functionCall": {"name": "web_search", "args": {"query": "btc"}}}]},
                    "_finish": "tool_calls",
                }
            return {
                "_agy_conversation_id": "conv-step-1",
                "content": {"role": "model", "parts": [{"text": "BTC = $100k"}]},
                "_finish": "stop",
            }

        with (
            patch.object(agent_loop, "AgentWorkspace", return_value=workspace),
            patch.object(agent_loop, "_sonnet_call", side_effect=fake_sonnet),
            patch.object(agent_loop, "_fc_search", new=AsyncMock(return_value="BTC 100k")),
            patch("state.chat_workspaces", new={}),
        ):
            out, _ = asyncio.run(agent_loop.run_agent("курс биткоина", 111222, "User", AsyncMock()))

        self.assertEqual(out, "BTC = $100k")
        self.assertEqual(seen_conv_ids, ["", "conv-step-1"])

    def test_helper_llm_and_image_relevance_prefer_free_pools_before_antigravity(self):
        import agent.media as agent_media
        import agent.search as agent_search

        omni_text = AsyncMock(return_value="from omni")
        with (
            patch("services.groq_service.generate_text_with_groq", new=AsyncMock(return_value="translated")),
            patch.object(agent_media, "omniroute_text", omni_text),
        ):
            translated = asyncio.run(agent_media._helper_llm_text("translate hi"))
        self.assertEqual(translated, "translated")
        omni_text.assert_not_awaited()

        omni_img = AsyncMock(return_value="NO")
        with (
            patch("services.nvidia_vision.analyze_image", new=AsyncMock(return_value="YES")),
            patch.object(agent_search, "analyze_image_with_omniroute", omni_img),
        ):
            rel = asyncio.run(agent_search._image_is_relevant(b"\xff\xd8\xff", "cat"))
        self.assertTrue(rel)
        omni_img.assert_not_awaited()

    def test_omniroute_chat_omits_non_default_temperature_for_subq_savant(self):
        import services.omniroute_service as omniroute

        sent_payloads = []

        class FakeResp:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def json(self, content_type=None):
                return {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "OK"}}]}

        class FakeSession:
            def post(self, url, json=None, headers=None, timeout=None):
                sent_payloads.append(dict(json or {}))
                return FakeResp()

        with (
            patch.object(omniroute, "AGY_DIRECT_MODE", False),
            patch.object(omniroute, "OMNIROUTE_BASE_URL", "https://example.invalid/v1"),
            patch.object(omniroute, "OMNIROUTE_API_KEY", "test-key"),
            patch("utils.get_http_session", new=AsyncMock(return_value=FakeSession())),
        ):
            data = asyncio.run(omniroute.omniroute_chat(
                messages=[{"role": "user", "content": "hi"}],
                model="subq-savant-1.4",
                temperature=0.25,
                retries=0,
            ))

        self.assertEqual(data["choices"][0]["message"]["content"], "OK")
        self.assertEqual(len(sent_payloads), 1)
        self.assertNotIn("temperature", sent_payloads[0])

    def test_deepseek_service_uses_env_key_on_custom_host_and_handles_reasoning_model(self):
        import services.deepseek_service as ds

        sent_payloads = []

        class FakeResp:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def json(self, content_type=None):
                return {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "Готово"}}]}

        class FakeSession:
            def post(self, url, json=None, headers=None, timeout=None):
                sent_payloads.append(dict(json or {}))
                return FakeResp()

        with (
            patch.object(ds, "DEEPSEEK_BASE", "https://example.invalid/v1"),
            patch.object(ds, "DEEPSEEK_API_KEY", "test-env-key"),
            patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-env-key"}, clear=False),
            patch("os.path.exists", return_value=False),
            patch("utils.get_http_session", new=AsyncMock(return_value=FakeSession())),
        ):
            keys = asyncio.run(ds.load_deepseek_keys())
            out = asyncio.run(ds.deepseek_text("hi", model="subq-savant-1.4", temperature=0.3, max_tokens=40))

        self.assertEqual(keys, ["test-env-key"])
        self.assertEqual(out, "Готово")
        self.assertEqual(len(sent_payloads), 1)
        self.assertNotIn("temperature", sent_payloads[0])
        self.assertNotIn("thinking", sent_payloads[0])
        self.assertGreaterEqual(sent_payloads[0]["max_tokens"], 1024)

    def test_collect_sse_completion_stops_immediately_on_done_without_waiting_for_eof(self):
        import services.omniroute_service as omniroute

        hung = False

        class HangingAfterDoneContent:
            async def iter_any(self):
                nonlocal hung
                yield 'data: {"choices":[{"index":0,"delta":{"content":"Привет"},"finish_reason":"stop"}]}\n\n'.encode("utf-8")
                yield b"data: [DONE]\n\n"
                hung = True
                raise AssertionError("iter_any should not be polled after data: [DONE]")

        resp = SimpleNamespace(content=HangingAfterDoneContent())
        data = asyncio.run(omniroute._collect_sse_completion(cast(Any, resp)))
        self.assertFalse(hung)
        self.assertEqual(data["choices"][0]["message"]["content"], "Привет")

    def test_collect_sse_completion_times_out_when_only_keepalive_comments_arrive(self):
        import services.omniroute_service as omniroute

        class KeepaliveOnlyContent:
            async def iter_any(self):
                for _ in range(10):
                    await asyncio.sleep(0.05)
                    yield b": keepalive\n\n"

        resp = SimpleNamespace(content=KeepaliveOnlyContent())
        with self.assertRaises(asyncio.TimeoutError):
            asyncio.run(omniroute._collect_sse_completion(
                cast(Any, resp),
                first_data_timeout=0.12,
            ))

    def test_omniroute_chat_retries_with_fresh_connection_on_sse_timeout(self):
        import services.omniroute_service as omniroute

        sent_headers = []
        sent_payloads = []

        class OkSseContent:
            async def iter_any(self):
                yield 'data: {"choices":[{"index":0,"delta":{"content":"Ок"},"finish_reason":"stop"}]}\n\n'.encode("utf-8")
                yield b"data: [DONE]\n\n"

        class OkSseResp:
            status = 200
            content = OkSseContent()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class TimeoutResp:
            async def __aenter__(self):
                raise asyncio.TimeoutError()

            async def __aexit__(self, *args):
                return False

        responses = [TimeoutResp(), OkSseResp()]

        class FakeSession:
            def post(self, url, json=None, headers=None, timeout=None):
                sent_payloads.append(dict(json or {}))
                sent_headers.append(dict(headers or {}))
                return responses.pop(0)

        with (
            patch.object(omniroute, "AGY_DIRECT_MODE", False),
            patch.object(omniroute, "OMNIROUTE_BASE_URL", "https://example.invalid/v1"),
            patch.object(omniroute, "OMNIROUTE_API_KEY", "test-key"),
            patch("utils.get_http_session", new=AsyncMock(return_value=FakeSession())),
            patch("asyncio.sleep", new=AsyncMock()),
        ):
            res = asyncio.run(omniroute.omniroute_chat(
                messages=[{"role": "user", "content": "Спасибо"}],
                model="subq-savant-1.4",
                progress_cb=lambda _info: None,
                retries=2,
            ))

        self.assertEqual(res["choices"][0]["message"]["content"], "Ок")
        self.assertEqual([p["stream"] for p in sent_payloads], [True, True])
        self.assertEqual(sent_headers[1].get("Connection"), "close")


class NoHardcodeAuditTest(unittest.TestCase):
    def test_no_hardcoded_secrets_or_personal_ids_in_source(self):
        forbidden_patterns = (
            ("hex API key literal", re.compile(r"\bsk-[a-f0-9]{16,}\b")),
            ("hardcoded OmniRoute IP:port", re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}:20128\b")),
            ("hardcoded supergroup chat id", re.compile(r"-100\d{10}\b")),
            ("hardcoded absolute project path", re.compile(r"/root/Projects/NanoHatani")),
        )
        source_files = (
            list(ROOT.glob("*.py"))
            + list((ROOT / "agent").glob("*.py"))
            + list((ROOT / "handlers").glob("*.py"))
            + list((ROOT / "services").glob("*.py"))
            + list((ROOT / "database").glob("*.py"))
            + list((ROOT / "keys").glob("*.py"))
            + [ROOT / "figma_plugin" / "code.js", ROOT / "figma_plugin" / "manifest.json"]
        )
        for path in source_files:
            content = path.read_text(encoding="utf-8")
            for label, pattern in forbidden_patterns:
                match = pattern.search(content)
                self.assertIsNone(
                    match,
                    f"Hardcoded {label} ({match.group(0)!r}) found in {path.relative_to(ROOT)}" if match else "",
                )

    def test_no_scattered_provider_urls_outside_config(self):
        provider_url_re = re.compile(
            r"https://(?:api\.firecrawl\.dev|api\.openai\.com|api\.replicate\.com|"
            r"integrate\.api\.nvidia\.com|ai\.api\.nvidia\.com|api\.groq\.com|"
            r"generativelanguage\.googleapis\.com|api\.figma\.com|api\.sunoapi\.org|"
            r"sunoapiorg\.redpandaai\.co|r\.jina\.ai)"
        )
        for folder in ("agent", "handlers", "services", "database", "keys"):
            for path in (ROOT / folder).glob("*.py"):
                for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    stripped = line.strip()
                    if stripped.startswith("#"):
                        continue
                    self.assertIsNone(
                        provider_url_re.search(line),
                        f"Hardcoded provider URL in {path.relative_to(ROOT)}:{lineno}: {stripped}",
                    )


if __name__ == "__main__":
    unittest.main()
