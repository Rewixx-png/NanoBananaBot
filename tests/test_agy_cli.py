"""Unit tests for direct Antigravity CLI (`agy`) backend and OmniRoute delegation."""

import asyncio
import base64
import json
import os
import unittest
from unittest.mock import AsyncMock, patch


class AgyCliBackendTests(unittest.TestCase):
    def test_normalize_agy_model_strips_prefixes(self):
        from services.agy_cli_service import _normalize_agy_model

        self.assertEqual(_normalize_agy_model("agy/gemini-4-hydrogen-low"), "gemini-4-hydrogen-low")
        self.assertEqual(_normalize_agy_model("antigravity/gemini-4-neon-xhigh"), "gemini-4-neon-xhigh")
        self.assertEqual(_normalize_agy_model("gemini-3.8-flash-low"), "gemini-3.8-flash-low")

    def test_agy_chat_vision_writes_temp_images_and_parses_response(self):
        import services.agy_cli_service as agy_srv

        captured_cmds = []
        observed_files = []

        class FakeProc:
            returncode = 0

            async def communicate(self):
                return (
                    json.dumps({"status": "SUCCESS", "response": "Красный квадрат"}).encode("utf-8"),
                    b"",
                )

        async def fake_exec(*cmd, **kwargs):
            captured_cmds.append(list(cmd))
            cwd = kwargs.get("cwd")
            if cwd and os.path.isdir(cwd):
                observed_files.extend(os.listdir(cwd))
            return FakeProc()

        b64_png = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Что на фото?"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_png}"}},
            ],
        }]

        with (
            patch.object(agy_srv, "is_agy_cli_available", return_value=True),
            patch("asyncio.create_subprocess_exec", side_effect=fake_exec),
        ):
            res = asyncio.run(agy_srv.agy_chat(messages=messages, model="agy/gemini-4-hydrogen-low"))

        self.assertEqual(res["choices"][0]["message"]["content"], "Красный квадрат")
        self.assertEqual(observed_files, ["image_01.png"])
        self.assertIn("--dangerously-skip-permissions", captured_cmds[0])
        self.assertIn("gemini-4-hydrogen-low", captured_cmds[0])

    def test_agy_chat_tools_converts_structured_output_to_openai_tool_calls(self):
        import services.agy_cli_service as agy_srv

        class FakeProc:
            returncode = 0

            async def communicate(self):
                payload = {
                    "status": "SUCCESS",
                    "response": "",
                    "structured_output": {
                        "content": None,
                        "tool_calls": [{"name": "web_search", "arguments": {"query": "погода"}}],
                    },
                }
                return json.dumps(payload).encode("utf-8"), b""

        tools = [{
            "type": "function",
            "function": {
                "name": "web_search",
                "description": "Search web",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            },
        }]

        with (
            patch.object(agy_srv, "is_agy_cli_available", return_value=True),
            patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=FakeProc())),
        ):
            res = asyncio.run(agy_srv.agy_chat(
                messages=[{"role": "user", "content": "погода"}],
                tools=tools,
                model="agy/gemini-4-hydrogen-low",
            ))

        choice = res["choices"][0]
        self.assertEqual(choice["finish_reason"], "tool_calls")
        tc = choice["message"]["tool_calls"][0]
        self.assertEqual(tc["function"]["name"], "web_search")
        self.assertEqual(json.loads(tc["function"]["arguments"]), {"query": "погода"})

    def test_omniroute_chat_routes_to_agy_when_direct_mode_enabled(self):
        import services.omniroute_service as omni

        agy_mock = AsyncMock(return_value={
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "OK"}}],
        })
        with (
            patch.object(omni, "AGY_DIRECT_MODE", True),
            patch.object(omni, "is_agy_cli_available", return_value=True),
            patch.object(omni, "agy_chat", agy_mock),
        ):
            out = asyncio.run(omni.omniroute_chat(messages=[{"role": "user", "content": "hi"}]))

        self.assertEqual(out["choices"][0]["message"]["content"], "OK")
        agy_mock.assert_awaited_once()

    def test_agy_chat_tools_parses_json_from_response_when_structured_output_missing(self):
        import services.agy_cli_service as agy_srv

        class FakeProc:
            returncode = 0

            async def communicate(self):
                payload = {
                    "status": "SUCCESS",
                    "response": '{"content": "Ну чё надо?", "tool_calls": []}',
                }
                return json.dumps(payload).encode("utf-8"), b""

        tools = [{
            "type": "function",
            "function": {"name": "reply", "description": "Reply", "parameters": {"type": "object", "properties": {}}},
        }]

        with (
            patch.object(agy_srv, "is_agy_cli_available", return_value=True),
            patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=FakeProc())),
        ):
            res = asyncio.run(agy_srv.agy_chat(
                messages=[{"role": "user", "content": "привет"}],
                tools=tools,
                model="agy/gemini-4-hydrogen-low",
            ))

        self.assertEqual(res["choices"][0]["finish_reason"], "stop")
        self.assertEqual(res["choices"][0]["message"]["content"], "Ну чё надо?")

    def test_agy_chat_unwraps_double_nested_json_in_structured_output(self):
        import services.agy_cli_service as agy_srv

        class FakeProc:
            returncode = 0

            async def communicate(self):
                payload = {
                    "status": "SUCCESS",
                    "response": "",
                    "structured_output": {
                        "content": '{"content": "Чистый ответ", "tool_calls": []}',
                        "tool_calls": [],
                    },
                }
                return json.dumps(payload).encode("utf-8"), b""

        tools = [{
            "type": "function",
            "function": {"name": "reply", "description": "Reply", "parameters": {"type": "object", "properties": {}}},
        }]

        with (
            patch.object(agy_srv, "is_agy_cli_available", return_value=True),
            patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=FakeProc())),
        ):
            res = asyncio.run(agy_srv.agy_chat(
                messages=[{"role": "user", "content": "тест"}],
                tools=tools,
                model="agy/gemini-4-hydrogen-low",
            ))

        self.assertEqual(res["choices"][0]["message"]["content"], "Чистый ответ")

    def test_agy_chat_passes_explicit_effort_and_returns_conversation_id(self):
        import services.agy_cli_service as agy_srv

        captured_cmds = []

        class FakeProc:
            returncode = 0

            async def communicate(self):
                payload = {
                    "conversation_id": "conv-123",
                    "status": "SUCCESS",
                    "response": "ok",
                    "num_turns": 1,
                    "usage": {"input_tokens": 1000, "cache_read_tokens": 0, "output_tokens": 5},
                }
                return json.dumps(payload).encode("utf-8"), b""

        async def fake_exec(*cmd, **kwargs):
            captured_cmds.append(list(cmd))
            return FakeProc()

        with (
            patch.object(agy_srv, "is_agy_cli_available", return_value=True),
            patch("asyncio.create_subprocess_exec", side_effect=fake_exec),
        ):
            res = asyncio.run(agy_srv.agy_chat(
                messages=[{"role": "user", "content": "hi"}],
                model="agy/gemini-4-hydrogen-low",
            ))

        self.assertIn("--effort", captured_cmds[0])
        effort_idx = captured_cmds[0].index("--effort")
        self.assertEqual(captured_cmds[0][effort_idx + 1], "low")
        self.assertEqual(res.get("_agy_conversation_id"), "conv-123")

    def test_agy_chat_resumes_conversation_with_delta_only_and_falls_back_on_error(self):
        import services.agy_cli_service as agy_srv

        captured_cmds = []

        class FakeResumeOk:
            returncode = 0

            async def communicate(self):
                payload = {
                    "conversation_id": "conv-abc",
                    "status": "SUCCESS",
                    "structured_output": {"content": "Готово", "tool_calls": []},
                    "usage": {"input_tokens": 12000, "cache_read_tokens": 9000, "output_tokens": 20},
                }
                return json.dumps(payload).encode("utf-8"), b""

        async def fake_exec_ok(*cmd, **kwargs):
            captured_cmds.append(list(cmd))
            return FakeResumeOk()

        messages = [
            {"role": "user", "content": "найди погоду"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "web_search", "arguments": '{"query":"погода"}'}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "+20C солнечно"},
        ]
        tools = [{"type": "function", "function": {"name": "web_search", "description": "Search", "parameters": {"type": "object", "properties": {}}}}]

        with (
            patch.object(agy_srv, "is_agy_cli_available", return_value=True),
            patch("asyncio.create_subprocess_exec", side_effect=fake_exec_ok),
        ):
            res = asyncio.run(agy_srv.agy_chat(
                messages=messages,
                system_prompt="BIG SYSTEM PROMPT",
                tools=tools,
                model="agy/gemini-4-hydrogen-low",
                conversation_id="conv-abc",
            ))

        self.assertEqual(res["choices"][0]["message"]["content"], "Готово")
        self.assertIn("--conversation", captured_cmds[0])
        p_idx = captured_cmds[0].index("-p")
        sent_prompt = captured_cmds[0][p_idx + 1]
        self.assertIn("+20C солнечно", sent_prompt)
        self.assertNotIn("BIG SYSTEM PROMPT", sent_prompt)

        # Now verify fallback to fresh session when resume returns non-zero
        fallback_cmds = []

        class FakeFail:
            returncode = 1

            async def communicate(self):
                return b"", b"conversation not found"

        async def fake_exec_fallback(*cmd, **kwargs):
            fallback_cmds.append(list(cmd))
            return FakeFail() if len(fallback_cmds) == 1 else FakeResumeOk()

        with (
            patch.object(agy_srv, "is_agy_cli_available", return_value=True),
            patch("asyncio.create_subprocess_exec", side_effect=fake_exec_fallback),
        ):
            res2 = asyncio.run(agy_srv.agy_chat(
                messages=messages,
                system_prompt="BIG SYSTEM PROMPT",
                tools=tools,
                model="agy/gemini-4-hydrogen-low",
                conversation_id="stale-conv",
            ))

        self.assertEqual(len(fallback_cmds), 2)
        self.assertIn("--conversation", fallback_cmds[0])
        self.assertNotIn("--conversation", fallback_cmds[1])
        self.assertIn("BIG SYSTEM PROMPT", fallback_cmds[1][fallback_cmds[1].index("-p") + 1])
        self.assertEqual(res2["choices"][0]["message"]["content"], "Готово")

    def test_shrink_image_for_vision_and_video_contact_sheet(self):
        import io
        from PIL import Image
        from services.agy_cli_service import _shrink_image_for_vision
        from services.omniroute_service import _build_video_contact_sheet

        buf = io.BytesIO()
        Image.new("RGB", (2000, 1000), (10, 120, 220)).save(buf, format="PNG")
        shrunk, ext = _shrink_image_for_vision(buf.getvalue(), ".png", max_side=1024)
        self.assertEqual(ext, ".jpg")
        with Image.open(io.BytesIO(shrunk)) as im:
            self.assertEqual(max(im.size), 1024)

        frames = []
        for col in ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)):
            fb = io.BytesIO()
            Image.new("RGB", (640, 360), col).save(fb, format="JPEG")
            frames.append(fb.getvalue())
        sheet = _build_video_contact_sheet(frames, duration=12.0)
        self.assertIsNotNone(sheet)
        assert sheet is not None
        with Image.open(io.BytesIO(sheet)) as im:
            self.assertEqual(im.format, "JPEG")
            self.assertLessEqual(im.width, 1024)


if __name__ == "__main__":
    unittest.main()
