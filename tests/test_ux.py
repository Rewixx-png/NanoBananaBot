import asyncio
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock, patch
import unittest


class UxContractsTest(unittest.TestCase):
    def test_public_command_menu_is_short_and_ordered(self):
        from handlers.core import PUBLIC_COMMANDS

        self.assertEqual(
            [command.command for command in PUBLIC_COMMANDS],
            ["start", "help", "image", "video", "music", "tts", "voice", "up", "clear"],
        )
        self.assertTrue(all(command.description for command in PUBLIC_COMMANDS))

    def test_main_menu_exposes_four_sections_and_help(self):
        from handlers.core import _main_menu_keyboard

        keyboard = _main_menu_keyboard()
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

        self.assertEqual(callbacks, [
            "menu:chat", "menu:create", "menu:voice", "menu:tools", "help:0",
        ])

    def test_create_section_uses_progressive_disclosure(self):
        from handlers.core import _section_view

        text, keyboard = _section_view("create")
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

        self.assertEqual(callbacks, [
            "guide:image", "guide:video", "guide:music", "guide:figma",
            "menu:home", "menu:close",
        ])

    def test_help_is_split_into_five_pages(self):
        from handlers.core import HELP_PAGES, _help_view

        self.assertEqual(len(HELP_PAGES), 5)
        for page in range(len(HELP_PAGES)):
            text, keyboard = _help_view(page)
            callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
            self.assertTrue(text.startswith("<b>"))
            self.assertIn("menu:home", callbacks)
            self.assertIn("menu:close", callbacks)

    def test_clear_requires_confirmation(self):
        from handlers.core import _clear_confirmation_keyboard

        keyboard = _clear_confirmation_keyboard()
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

        self.assertIn("menu:clear:confirm", callbacks)
        self.assertIn("menu:tools", callbacks)

    def test_action_callbacks_recheck_membership(self):
        from handlers.common import callback_has_access

        callback = SimpleNamespace(
            from_user=SimpleNamespace(id=42),
            message=SimpleNamespace(
                bot=object(),
                chat=SimpleNamespace(id=-1001),
            ),
            answer=AsyncMock(),
        )

        async def scenario():
            with patch("handlers.common.check_membership", new=AsyncMock(return_value=False)):
                return await callback_has_access(cast(Any, callback))

        self.assertFalse(asyncio.run(scenario()))
        call = callback.answer.await_args
        assert call is not None
        self.assertTrue(call.kwargs["show_alert"])

    def test_callback_middleware_blocks_resource_actions(self):
        from main import CallbackAccessMiddleware

        handler = AsyncMock(return_value="handled")
        event = SimpleNamespace(data="imgsel:request:model")

        async def scenario():
            with patch("main.callback_has_access", new=AsyncMock(return_value=False)):
                return await CallbackAccessMiddleware()(handler, cast(Any, event), {})

        self.assertIsNone(asyncio.run(scenario()))
        handler.assert_not_awaited()

    def test_callback_middleware_allows_safe_exit(self):
        from main import CallbackAccessMiddleware

        handler = AsyncMock(return_value="handled")
        event = SimpleNamespace(data="voice:cancel")

        async def scenario():
            with patch("main.callback_has_access", new=AsyncMock(return_value=False)) as access:
                result = await CallbackAccessMiddleware()(handler, cast(Any, event), {})
            access.assert_not_awaited()
            return result

        self.assertEqual(asyncio.run(scenario()), "handled")
        handler.assert_awaited_once()

    def test_image_prompt_request_survives_foreign_callback(self):
        from handlers.media_gen import handle_prompt_use
        from state import pending_prompt_requests

        pending_prompt_requests["req"] = {"user_id": 1}
        callback = SimpleNamespace(
            data="puse:req",
            from_user=SimpleNamespace(id=2),
            answer=AsyncMock(),
        )
        try:
            asyncio.run(handle_prompt_use(cast(Any, callback)))
            self.assertIn("req", pending_prompt_requests)
        finally:
            pending_prompt_requests.pop("req", None)

    def test_tts_request_survives_foreign_callback(self):
        from handlers.media_tts import handle_tts_generate
        from state import pending_tts_configs

        pending_tts_configs["req"] = {"user_id": 1}
        callback = SimpleNamespace(
            data="ttsgen:req",
            from_user=SimpleNamespace(id=2),
            answer=AsyncMock(),
        )
        try:
            asyncio.run(handle_tts_generate(cast(Any, callback)))
            self.assertIn("req", pending_tts_configs)
        finally:
            pending_tts_configs.pop("req", None)

    def test_music_request_survives_foreign_cancel(self):
        from handlers.music import _pending_music, music_cancel_callback

        edit_text = AsyncMock()
        _pending_music["req"] = {"user_id": 1}
        callback = SimpleNamespace(
            data="musiccancel:req",
            from_user=SimpleNamespace(id=2),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=edit_text),
        )
        try:
            asyncio.run(music_cancel_callback(cast(Any, callback)))
            self.assertIn("req", _pending_music)
            edit_text.assert_not_awaited()
        finally:
            _pending_music.pop("req", None)

    def test_voice_info_callbacks_fit_telegram_limit(self):
        from handlers.voice import _voice_info_keyboard

        keyboard = _voice_info_keyboard("voice-id-1234567890")
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

        self.assertTrue(all(len(data.encode("utf-8")) <= 64 for data in callbacks if data))
        self.assertTrue(all("Очень длинное имя" not in data for data in callbacks if data))

    def test_voice_menu_exposes_design_music_and_sfx(self):
        from handlers.voice import _main_menu_keyboard

        keyboard = _main_menu_keyboard()
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

        for expected in ("voice:tts", "voice:design", "voice:music", "voice:sfx", "voice:stt"):
            self.assertIn(expected, callbacks)
        self.assertTrue(all(len(data.encode("utf-8")) <= 64 for data in callbacks if data))

    def test_voice_settings_labels_v4(self):
        from handlers.voice import _settings_keyboard

        keyboard = _settings_keyboard({
            "tts_model": "eleven_v4",
            "stability": 0.5,
            "similarity_boost": 0.75,
            "style": 0.0,
            "speed": 1.0,
        })
        labels = [button.text for row in keyboard.inline_keyboard for button in row]

        self.assertIn("Модель: V4", labels)
        self.assertIn("Скорость: 1.0x", labels)

    def test_stt_diarization_labels_speakers(self):
        from services.elevenlabs_service import _format_stt_text

        text = _format_stt_text({
            "text": "Привет! Как дела?",
            "words": [
                {"type": "word", "text": "Привет!", "speaker_id": "speaker_0"},
                {"type": "spacing", "text": " ", "speaker_id": "speaker_0"},
                {"type": "word", "text": "Как", "speaker_id": "speaker_1"},
                {"type": "spacing", "text": " ", "speaker_id": "speaker_1"},
                {"type": "word", "text": "дела?", "speaker_id": "speaker_1"},
            ],
        })

        self.assertIn("Спикер 1: Привет!", text)
        self.assertIn("Спикер 2: Как дела?", text)
        self.assertIn("\n\n", text)

    def test_stt_single_speaker_uses_plain_text(self):
        from services.elevenlabs_service import _format_stt_text

        self.assertEqual(
            _format_stt_text({
                "text": " Одна реплика. ",
                "words": [{"type": "word", "text": "Одна", "speaker_id": "speaker_0"}],
            }),
            "Одна реплика.",
        )

    def test_payg_keys_rank_before_free_keys(self):
        from services.elevenlabs_service import TIER_ORDER

        self.assertLess(TIER_ORDER["payg"], TIER_ORDER["free"])
        self.assertEqual(TIER_ORDER["creator"], TIER_ORDER["payg"])

    def test_foreign_voice_delete_is_blocked_before_api_call(self):
        from handlers.voice import voice_callback

        callback = SimpleNamespace(
            data="voice:delete_confirm:voice-id",
            from_user=SimpleNamespace(id=2),
            answer=AsyncMock(),
            message=SimpleNamespace(),
        )
        state = AsyncMock()

        async def scenario():
            with (
                patch("handlers.voice.get_voice_by_id", new=AsyncMock(return_value=None)),
                patch("handlers.voice.elevenlabs_delete_voice", new=AsyncMock()) as delete_api,
            ):
                await voice_callback(cast(Any, callback), state)
            return delete_api

        delete_api = asyncio.run(scenario())
        delete_api.assert_not_awaited()
        call = callback.answer.await_args
        assert call is not None
        self.assertTrue(call.kwargs["show_alert"])

    def test_foreign_tts_voice_selection_preserves_pending_text(self):
        from handlers.voice import _voice_active_users, voice_callback

        user_id = 42
        _voice_active_users.add(user_id)
        state = AsyncMock()
        state.get_data.return_value = {"tts_text": "keep me"}
        callback = SimpleNamespace(
            data="voice:tts_sel:foreign-voice",
            from_user=SimpleNamespace(id=user_id),
            answer=AsyncMock(),
            bot=SimpleNamespace(send_message=AsyncMock()),
            message=SimpleNamespace(chat=SimpleNamespace(id=7), edit_text=AsyncMock()),
        )
        tts = AsyncMock(return_value=None)
        settings = {"tts_model": "eleven_v3", "stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "speed": 1.0}
        try:
            with (
                patch("handlers.voice.get_voice_by_id", new=AsyncMock(return_value=None)),
                patch("handlers.voice.get_settings", new=AsyncMock(return_value=settings)),
                patch("handlers.voice.elevenlabs_tts", new=tts),
            ):
                asyncio.run(voice_callback(cast(Any, callback), state))
            tts.assert_not_awaited()
            state.clear.assert_not_awaited()
            self.assertIn(user_id, _voice_active_users)
            self.assertTrue(callback.answer.await_args.kwargs["show_alert"])
        finally:
            _voice_active_users.discard(user_id)

    def test_foreign_changer_voice_selection_preserves_pending_audio(self):
        from handlers.voice import _CHANGER_AUDIO, process_changer_voice_select

        user_id = 42
        pending = {"vocals": b"voice", "instrumental": b"music"}
        _CHANGER_AUDIO[user_id] = pending
        state = AsyncMock()
        callback = SimpleNamespace(
            data="vc:foreign-voice",
            from_user=SimpleNamespace(id=user_id),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock()),
        )
        changer = AsyncMock(return_value=(None, "denied"))
        try:
            with (
                patch("handlers.voice.get_voice_by_id", new=AsyncMock(return_value=None)),
                patch("handlers.voice.elevenlabs_voice_changer", new=changer),
            ):
                asyncio.run(process_changer_voice_select(cast(Any, callback), state))
            changer.assert_not_awaited()
            self.assertIs(_CHANGER_AUDIO.get(user_id), pending)
            state.clear.assert_not_awaited()
            self.assertTrue(callback.answer.await_args.kwargs["show_alert"])
        finally:
            _CHANGER_AUDIO.pop(user_id, None)

    def test_foreign_speech_voice_selection_preserves_pending_audio(self):
        from handlers.voice import _CHANGE_AUDIO, process_change_voice_select

        user_id = 42
        _CHANGE_AUDIO[user_id] = b"audio"
        state = AsyncMock()
        callback = SimpleNamespace(
            data="change:foreign-voice",
            from_user=SimpleNamespace(id=user_id),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock()),
        )
        changer = AsyncMock(return_value=(None, "denied"))
        try:
            with (
                patch("handlers.voice.get_voice_by_id", new=AsyncMock(return_value=None)),
                patch("handlers.voice.elevenlabs_voice_changer", new=changer),
            ):
                asyncio.run(process_change_voice_select(cast(Any, callback), state))
            changer.assert_not_awaited()
            self.assertEqual(_CHANGE_AUDIO.get(user_id), b"audio")
            state.clear.assert_not_awaited()
            self.assertTrue(callback.answer.await_args.kwargs["show_alert"])
        finally:
            _CHANGE_AUDIO.pop(user_id, None)

    def test_builtin_voice_selection_skips_ownership_lookup(self):
        from handlers.voice import _DEFAULT_VOICE_IDS, _can_use_voice

        lookup = AsyncMock(return_value=None)
        with patch("handlers.voice.get_voice_by_id", new=lookup):
            allowed = asyncio.run(_can_use_voice(42, next(iter(_DEFAULT_VOICE_IDS))))

        self.assertTrue(allowed)
        lookup.assert_not_awaited()

    def test_voice_cleanup_clears_every_transient_store(self):
        from handlers.voice import (
            _AUDIO_FOR_CLONE,
            _CHANGER_AUDIO,
            _CHANGE_AUDIO,
            _clear_voice_state,
            _voice_active_users,
        )

        user_id = 42
        _voice_active_users.add(user_id)
        _AUDIO_FOR_CLONE[user_id] = b"audio"
        _CHANGER_AUDIO[user_id] = b"changer"
        _CHANGE_AUDIO[user_id] = b"change"
        state = AsyncMock()

        asyncio.run(_clear_voice_state(user_id, state))

        self.assertNotIn(user_id, _voice_active_users)
        self.assertNotIn(user_id, _AUDIO_FOR_CLONE)
        self.assertNotIn(user_id, _CHANGER_AUDIO)
        self.assertNotIn(user_id, _CHANGE_AUDIO)
        state.clear.assert_awaited_once()

    def test_voice_entry_edit_failure_rolls_back_state(self):
        from handlers.voice import _voice_active_users, voice_callback

        user_id = 42
        state = AsyncMock()
        bot = SimpleNamespace(send_message=AsyncMock())
        callback = SimpleNamespace(
            data="voice:tts",
            from_user=SimpleNamespace(id=user_id),
            answer=AsyncMock(),
            bot=bot,
            message=SimpleNamespace(
                chat=SimpleNamespace(id=7),
                edit_text=AsyncMock(side_effect=RuntimeError("edit failed")),
            ),
        )

        asyncio.run(voice_callback(cast(Any, callback), state))

        self.assertNotIn(user_id, _voice_active_users)
        state.clear.assert_awaited_once()

    def test_voice_entry_state_failure_rolls_back_active_marker(self):
        from handlers.voice import _voice_active_users, voice_callback

        user_id = 43
        state = AsyncMock()
        state.set_state.side_effect = RuntimeError("state failed")
        bot = SimpleNamespace(send_message=AsyncMock())
        callback = SimpleNamespace(
            data="voice:tts",
            from_user=SimpleNamespace(id=user_id),
            answer=AsyncMock(),
            bot=bot,
            message=SimpleNamespace(chat=SimpleNamespace(id=7), edit_text=AsyncMock()),
        )

        asyncio.run(voice_callback(cast(Any, callback), state))

        self.assertNotIn(user_id, _voice_active_users)
        state.clear.assert_awaited_once()
        callback.message.edit_text.assert_not_awaited()

    def test_tts_selection_keeps_text_when_settings_fail(self):
        from handlers.voice import _voice_active_users, voice_callback

        user_id = 42
        _voice_active_users.add(user_id)
        state = AsyncMock()
        state.get_data.return_value = {"tts_text": "keep me"}
        callback = SimpleNamespace(
            data="voice:tts_sel:21m00Tcm4TlvDq8ikWAM",
            from_user=SimpleNamespace(id=user_id),
            answer=AsyncMock(),
            bot=SimpleNamespace(send_message=AsyncMock()),
            message=SimpleNamespace(chat=SimpleNamespace(id=7), edit_text=AsyncMock()),
        )
        try:
            with patch("handlers.voice.get_settings", new=AsyncMock(side_effect=RuntimeError("db down"))):
                asyncio.run(voice_callback(cast(Any, callback), state))
            state.clear.assert_not_awaited()
            self.assertIn(user_id, _voice_active_users)
        finally:
            _voice_active_users.discard(user_id)
    def test_user_cooldowns_are_reduced_threefold(self):
        from config import FULL_ACCESS_CHAT_IMAGE_COOLDOWN, IMAGE_COOLDOWN_SECONDS, TEXT_COOLDOWN_SECONDS
        from handlers.common import _RANDOM_MEDIA_MIN_INTERVAL
        from handlers.media_gen import VIDEO_COOLDOWN
        from handlers.media_tts import TTS_COOLDOWN_SECONDS
        from handlers.music import _COOLDOWN as MUSIC_COOLDOWN

        self.assertEqual(FULL_ACCESS_CHAT_IMAGE_COOLDOWN, 10)
        self.assertEqual(IMAGE_COOLDOWN_SECONDS, 10)
        self.assertAlmostEqual(TEXT_COOLDOWN_SECONDS, 5 / 3)
        self.assertEqual(VIDEO_COOLDOWN, 20)
        self.assertEqual(TTS_COOLDOWN_SECONDS, 10)
        self.assertEqual(MUSIC_COOLDOWN, 20)
        self.assertEqual(_RANDOM_MEDIA_MIN_INTERVAL, 10)


    def test_invalid_image_input_does_not_start_cooldown(self):
        from handlers.media_gen import cmd_image
        from state import user_image_cooldowns

        user_id = 9001
        user_image_cooldowns.pop(user_id, None)
        message = SimpleNamespace(
            media_group_id=None,
            chat=SimpleNamespace(type="private", id=1),
            from_user=SimpleNamespace(id=user_id),
            text="/image",
            caption=None,
            photo=None,
            reply=AsyncMock(),
        )
        with patch("handlers.media_gen._track_user"):
            asyncio.run(cmd_image(cast(Any, message)))
        self.assertNotIn(user_id, user_image_cooldowns)

    def test_invalid_video_input_does_not_start_cooldown(self):
        from handlers.media_video import cmd_video
        from state import user_video_cooldowns

        user_id = 9002
        user_video_cooldowns.pop(user_id, None)
        message = SimpleNamespace(
            bot=object(),
            chat=SimpleNamespace(id=1),
            from_user=SimpleNamespace(id=user_id),
            text="/video",
            caption=None,
            photo=None,
            reply=AsyncMock(),
        )
        with patch("handlers.media_video.check_membership", new=AsyncMock(return_value=True)):
            asyncio.run(cmd_video(cast(Any, message)))
        self.assertNotIn(user_id, user_video_cooldowns)

    def test_invalid_tts_input_does_not_start_cooldown(self):
        from handlers.media_tts import cmd_tts
        from state import user_tts_cooldowns

        user_id = 9003
        user_tts_cooldowns.pop(user_id, None)
        message = SimpleNamespace(
            bot=object(),
            chat=SimpleNamespace(type="private", id=1),
            from_user=SimpleNamespace(id=user_id),
            text="/tts",
            reply=AsyncMock(),
        )
        with (
            patch("handlers.media_tts._track_user"),
            patch("handlers.media_tts.check_membership", new=AsyncMock(return_value=True)),
        ):
            asyncio.run(cmd_tts(cast(Any, message)))
        self.assertNotIn(user_id, user_tts_cooldowns)

    def test_voice_tts_preview_escapes_user_text(self):
        from handlers.voice import process_tts_text

        state = AsyncMock()
        message = SimpleNamespace(
            text="<b>unsafe & text</b>",
            from_user=SimpleNamespace(id=1),
            reply=AsyncMock(),
        )
        with patch("handlers.voice.get_voices", new=AsyncMock(return_value=[])):
            asyncio.run(process_tts_text(cast(Any, message), state))
        rendered = message.reply.await_args.args[0]
        self.assertIn("&lt;b&gt;unsafe &amp; text&lt;/b&gt;", rendered)

    def test_image_prompt_result_escapes_model_text(self):
        from handlers.media_gen import _run_prompt_generation
        from state import pending_prompt_requests

        pending_prompt_requests["req"] = {"prompt": "p", "images_bytes": [], "prev_prompts": []}
        callback = SimpleNamespace(answer=AsyncMock(), message=SimpleNamespace(edit_text=AsyncMock()))
        try:
            with patch(
                "handlers.media_gen.generate_image_prompt",
                new=AsyncMock(return_value=("<tag>&", "<перевод>&", None)),
            ):
                asyncio.run(_run_prompt_generation(cast(Any, callback), "req"))
            rendered = callback.message.edit_text.await_args_list[-1].args[0]
            self.assertIn("&lt;tag&gt;&amp;", rendered)
            self.assertIn("&lt;перевод&gt;&amp;", rendered)
        finally:
            pending_prompt_requests.pop("req", None)

    def test_music_model_choice_opens_provider_settings_without_generating(self):
        """Picking a model shows that provider's settings; generation needs a second press."""
        from handlers.music import _pending_music, music_model_callback
        from state import pending_lyria_configs, pending_suno_configs

        for provider, model_key, store in (("suno", "suno-v6", pending_suno_configs),
                                           ("lyria", "lyria-35", pending_lyria_configs)):
            with self.subTest(provider=provider):
                message = SimpleNamespace(edit_text=AsyncMock())
                _pending_music["req"] = {"user_id": 1, "prompt": "<verse>&", "chat_id": 1}
                callback = SimpleNamespace(
                    data=f"musicsel:req:{provider}:{model_key}",
                    from_user=SimpleNamespace(id=1),
                    answer=AsyncMock(),
                    message=message,
                )
                try:
                    with patch("handlers.music.generate_music", new=AsyncMock()) as lyria_gen, \
                         patch("handlers.music.generate_suno", new=AsyncMock()) as suno_gen:
                        asyncio.run(music_model_callback(cast(Any, callback)))
                    lyria_gen.assert_not_awaited()
                    suno_gen.assert_not_awaited()
                    self.assertIn("req", store)
                    self.assertEqual(store["req"]["model"], model_key)
                    self.assertEqual(store["req"]["provider"], provider)
                    # The idea is echoed back to the user and must be escaped.
                    self.assertIn("&lt;verse&gt;&amp;", message.edit_text.await_args.args[0])
                finally:
                    store.pop("req", None)
                    _pending_music.pop("req", None)

    def test_suno_payload_keeps_idea_and_style(self):
        from services.suno_service import build_payload

        both = build_payload("ночная поездка по Москве", "V6", {
            "style": "synthwave", "lyrics": "line", "duration": 60,
        })
        self.assertIn("ночная поездка по Москве", both["style"])
        self.assertIn("synthwave", both["style"])

        idea_only = build_payload("только идея", "V6", {"duration": 60})
        self.assertEqual(idea_only["style"], "только идея")

        style_only = build_payload("", "V6", {"style": "только стиль", "duration": 60})
        self.assertEqual(style_only["style"], "только стиль")

    def test_music_lyrics_buffer_caps_at_limit(self):
        from config import SUNO_LYRICS_MAX_CHARS
        from handlers.music import _append_lyrics

        buffer, truncated = _append_lyrics("", "a" * 3000)
        self.assertFalse(truncated)
        buffer, truncated = _append_lyrics(buffer, "b" * 3000)
        self.assertTrue(truncated)
        self.assertEqual(len(buffer), SUNO_LYRICS_MAX_CHARS)
        self.assertTrue(buffer.endswith("b"))

    def test_music_long_lyrics_are_sent_as_document(self):
        from handlers.music import _send_lyrics

        bot = SimpleNamespace(send_message=AsyncMock(), send_document=AsyncMock())
        asyncio.run(_send_lyrics(bot, 1, None, "Title", "x" * 4000))
        bot.send_document.assert_awaited_once()
        bot.send_message.assert_not_awaited()

        short_bot = SimpleNamespace(send_message=AsyncMock(), send_document=AsyncMock())
        asyncio.run(_send_lyrics(short_bot, 1, None, "Title", "short lyrics"))
        short_bot.send_message.assert_awaited_once()
        short_bot.send_document.assert_not_awaited()

    def test_music_quick_screen_hides_technical_settings(self):
        from handlers.common import _SUNO_CFG_DEFAULTS, _suno_quick_keyboard, _suno_quick_text
        from state import pending_suno_configs

        pending_suno_configs["req"] = {
            "label": "Suno V6", "prompt": "<idea>&",
            "cfg": dict(_SUNO_CFG_DEFAULTS), "view": "quick",
        }
        try:
            text = _suno_quick_text("req")
            self.assertIn("&lt;idea&gt;&amp;", text)
            self.assertNotIn("styleWeight", text)
            self.assertNotIn("weirdness", text)
            labels = [b.text for row in _suno_quick_keyboard("req").inline_keyboard for b in row]
            self.assertIn("Сгенерировать", labels)
            self.assertIn("Все настройки", labels)
            self.assertIn("Текст песни", labels)
        finally:
            pending_suno_configs.pop("req", None)

    def test_music_multi_message_lyrics_collector(self):
        from handlers.common import _SUNO_CFG_DEFAULTS
        from handlers.music import _suno_awaiting_input
        from handlers.text_inputs import handle_suno_input
        from state import pending_suno_configs

        key = (10, 42)
        lyrics = "[Verse]\nline 1"
        pending_suno_configs["req"] = {
            "user_id": 42, "chat_id": 10, "cfg": dict(_SUNO_CFG_DEFAULTS),
        }
        _suno_awaiting_input[key] = {
            "request_id": "req", "field": "lyrics", "msg_id": 100,
            "multi": True, "buffer": "",
        }
        message = SimpleNamespace(
            text=lyrics,
            chat=SimpleNamespace(id=10),
            from_user=SimpleNamespace(id=42),
            bot=SimpleNamespace(edit_message_text=AsyncMock(), send_message=AsyncMock()),
            delete=AsyncMock(),
            reply=AsyncMock(),
        )
        try:
            result = asyncio.run(handle_suno_input(cast(Any, message), {}))
            self.assertTrue(result)
            self.assertEqual(_suno_awaiting_input[key]["buffer"], lyrics)
            message.delete.assert_awaited_once()
            message.bot.edit_message_text.assert_awaited_once()
            self.assertIn(f"Собрано: {len(lyrics)} /", message.bot.edit_message_text.await_args.kwargs["text"])
        finally:
            _suno_awaiting_input.pop(key, None)
            pending_suno_configs.pop("req", None)

    def test_music_rejects_model_from_the_wrong_provider(self):
        from handlers.music import _pending_music, music_model_callback
        from state import pending_lyria_configs

        _pending_music["req"] = {"user_id": 1, "prompt": "x", "chat_id": 1}
        callback = SimpleNamespace(
            data="musicsel:req:lyria:suno-v6",  # Suno model under the Lyria provider
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock()),
        )
        try:
            asyncio.run(music_model_callback(cast(Any, callback)))
            self.assertNotIn("req", pending_lyria_configs)
            self.assertIn("req", _pending_music)
        finally:
            _pending_music.pop("req", None)

    def test_music_ack_failure_keeps_pending_request(self):
        from handlers.music import _cooldowns, _pending_music, music_model_callback

        user_id = 42
        _pending_music["req"] = {"user_id": user_id, "prompt": "music", "chat_id": 1}
        _cooldowns.pop(user_id, None)
        callback = SimpleNamespace(
            data="musicsel:req:suno:suno-v6",
            from_user=SimpleNamespace(id=user_id),
            answer=AsyncMock(side_effect=RuntimeError("answer failed")),
            message=SimpleNamespace(),
        )
        try:
            with self.assertRaisesRegex(RuntimeError, "answer failed"):
                asyncio.run(music_model_callback(cast(Any, callback)))
            self.assertIn("req", _pending_music)
            self.assertNotIn(user_id, _cooldowns)
        finally:
            _pending_music.pop("req", None)
            _cooldowns.pop(user_id, None)

    def test_music_flow_offers_provider_model_and_settings_steps(self):
        """The three levels each offer a way back, and none strands the user."""
        from handlers.music import PROVIDERS, _model_keyboard, _provider_keyboard

        provider_kb = _provider_keyboard("req")
        provider_buttons = [b.text for row in provider_kb.inline_keyboard for b in row]
        provider_callbacks = {b.callback_data for row in provider_kb.inline_keyboard for b in row}

        self.assertEqual(len(PROVIDERS), 2)
        self.assertTrue(any("Lyria" in text for text in provider_buttons))
        self.assertTrue(any("Suno" in text for text in provider_buttons))
        self.assertIn("musiccancel:req", provider_callbacks)

        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                keyboard = _model_keyboard("req", provider)
                callbacks = [b.callback_data for row in keyboard.inline_keyboard for b in row]
                texts = [b.text for row in keyboard.inline_keyboard for b in row]

                # One button per model of this provider, plus back and cancel.
                self.assertEqual(len(texts), len(PROVIDERS[provider]['models']) + 2)
                self.assertIn("musicprovback:req", callbacks)
                self.assertIn("musiccancel:req", callbacks)
                # Models are namespaced by provider so a wrong pairing is rejectable.
                for model_key in PROVIDERS[provider]['models']:
                    self.assertIn(f"musicsel:req:{provider}:{model_key}", callbacks)

    def test_music_settings_screens_have_back_and_cancel(self):
        from handlers.common import _lyria_cfg_keyboard, _lyria_cfg_text, _suno_cfg_keyboard
        from state import pending_lyria_configs, pending_suno_configs

        pending_suno_configs["req"] = {"cfg": {}, "prompt": "x", "label": "L"}
        pending_lyria_configs["req"] = {"cfg": {}, "prompt": "x", "label": "L"}
        try:
            for provider, keyboard in (("suno", _suno_cfg_keyboard("req")),
                                       ("lyria", _lyria_cfg_keyboard("req"))):
                with self.subTest(provider=provider):
                    callbacks = [b.callback_data for row in keyboard.inline_keyboard for b in row]
                    self.assertIn(f"{provider}back:req", callbacks)
                    self.assertIn(f"{provider}cancel:req", callbacks)
                    self.assertIn(f"{provider}gen:req", callbacks)
                    # The generate callback must resolve to this provider.
                    self.assertTrue(any(c.startswith(f"{provider}cfg:req:") for c in callbacks))
            self.assertIn("Lyria", _lyria_cfg_text("req"))
        finally:
            pending_suno_configs.pop("req", None)
            pending_lyria_configs.pop("req", None)

    def test_settings_guard_resolves_provider_from_every_callback_kind(self):
        """A wrong provider derivation silently broke Lyria's input/back/cancel."""
        from handlers.music import _SETTINGS_SUFFIXES, _settings_guard
        from state import pending_lyria_configs, pending_suno_configs

        stores = {'suno': pending_suno_configs, 'lyria': pending_lyria_configs}
        for provider, store in stores.items():
            for suffix in _SETTINGS_SUFFIXES:
                with self.subTest(provider=provider, suffix=suffix):
                    rid = f"req_{provider}_{suffix}"
                    store[rid] = {"user_id": 1, "chat_id": 2, "cfg": {}}
                    callback = SimpleNamespace(
                        data=f"{provider}{suffix}:{rid}:extra:more",
                        from_user=SimpleNamespace(id=1),
                        answer=AsyncMock(),
                    )
                    try:
                        resolved, request_id, d = asyncio.run(_settings_guard(cast(Any, callback)))
                        self.assertEqual(resolved, provider)
                        self.assertEqual(request_id, rid)
                        self.assertIsNotNone(d)
                    finally:
                        store.pop(rid, None)

    def test_music_bare_command_asks_for_the_idea_instead_of_providers(self):
        from handlers.music import _pending_music, _music_awaiting_idea, cmd_music

        sent = {}

        async def fake_send(*args, **kwargs):
            sent.update(kwargs)
            return SimpleNamespace(message_id=7)

        message = SimpleNamespace(
            text="/music",
            chat=SimpleNamespace(id=-100, is_forum=False, type="supergroup"),
            from_user=SimpleNamespace(id=5, username="u", first_name="U"),
            message_thread_id=None,
            bot=SimpleNamespace(send_message=fake_send),
        )
        try:
            with patch("handlers.music.safe_send", new=AsyncMock(side_effect=fake_send)):
                asyncio.run(cmd_music(cast(Any, message)))

            self.assertIn((-100, 5), _music_awaiting_idea)
            # Studio hub and cancel — the provider list waits for the idea.
            callbacks = [b.callback_data for row in sent["reply_markup"].inline_keyboard for b in row]
            request_id = list(_pending_music)[0]
            self.assertEqual(callbacks, [f"ss:hub:{request_id}", f"musiccancel:{request_id}"])
            self.assertTrue(all(not c.startswith("musicprov:") for c in callbacks))
        finally:
            _music_awaiting_idea.pop((-100, 5), None)
            for rid in list(_pending_music):
                if _pending_music[rid].get("user_id") == 5:
                    _pending_music.pop(rid, None)

    def test_generation_keyboards_offer_back_or_cancel(self):
        from handlers.common import _providers_keyboard, _temp_keyboard, _tts_cfg_keyboard
        from handlers.media_video import _video_model_keyboard
        from state import pending_tts_configs

        pending_tts_configs["req"] = {"cfg": {}}
        try:
            keyboards = [
                _providers_keyboard("req", 1),
                _temp_keyboard("req"),
                _tts_cfg_keyboard("req"),
                _video_model_keyboard("req"),
            ]
            callbacks = [
                {button.callback_data for row in keyboard.inline_keyboard for button in row}
                for keyboard in keyboards
            ]
            self.assertIn("imgcancel:req", callbacks[0])
            self.assertIn("imgback:req", callbacks[1])
            self.assertIn("imgcancel:req", callbacks[1])
            self.assertIn("ttsback:req", callbacks[2])
            self.assertIn("ttsabort:req", callbacks[2])
            self.assertIn("veocancel:req", callbacks[3])
        finally:
            pending_tts_configs.pop("req", None)

    def test_image_cancel_clears_every_pending_stage(self):
        from handlers.media_gen import _nsfw_awaiting_input, handle_image_cancel
        from state import pending_image_requests, pending_nsfw_configs, pending_prompt_requests

        request = {"user_id": 1, "chat_id": 2}
        pending_image_requests["req"] = request.copy()
        pending_prompt_requests["req"] = request.copy()
        pending_nsfw_configs["req"] = request.copy()
        _nsfw_awaiting_input[(2, 1)] = {"request_id": "req"}
        callback = SimpleNamespace(
            data="imgcancel:req",
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock()),
        )
        try:
            asyncio.run(handle_image_cancel(cast(Any, callback)))
            self.assertNotIn("req", pending_image_requests)
            self.assertNotIn("req", pending_prompt_requests)
            self.assertNotIn("req", pending_nsfw_configs)
            self.assertNotIn((2, 1), _nsfw_awaiting_input)
        finally:
            pending_image_requests.pop("req", None)
            pending_prompt_requests.pop("req", None)
            pending_nsfw_configs.pop("req", None)
            _nsfw_awaiting_input.pop((2, 1), None)

    def test_clear_denial_explains_recovery(self):
        from handlers.core import cmd_clear

        message = SimpleNamespace(
            bot=object(),
            from_user=SimpleNamespace(id=1),
            chat=SimpleNamespace(id=2),
            reply=AsyncMock(),
        )
        with patch("handlers.core.check_membership", new=AsyncMock(return_value=False)):
            asyncio.run(cmd_clear(cast(Any, message)))
        text = message.reply.await_args.args[0]
        self.assertIn("вступи", text.lower())

    def test_dual_wrong_chat_explains_scope(self):
        from handlers.commands_misc import cmd_dual

        message = SimpleNamespace(chat=SimpleNamespace(id=0), reply=AsyncMock())
        asyncio.run(cmd_dual(cast(Any, message)))
        text = message.reply.await_args.args[0]
        self.assertIn("только", text.lower())
        self.assertIn("бесед", text.lower())

    def test_upscale_choice_uses_selected_mode_and_sends_document(self):
        from handlers.commands_misc import _upscale_pending, handle_upscale_choice

        request_id = "req"
        _upscale_pending[request_id] = {
            "user_id": 1,
            "chat_id": 2,
            "source_message_id": 3,
            "image_bytes": b"image",
            "message_thread_id": None,
        }
        bot = SimpleNamespace(send_document=AsyncMock(return_value=object()))
        message = SimpleNamespace(
            edit_text=AsyncMock(),
            delete=AsyncMock(side_effect=RuntimeError("delete failed")),
            bot=bot,
        )
        callback = SimpleNamespace(
            data=f"upscale:anime:{request_id}",
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            message=message,
        )
        upscale = AsyncMock(return_value=(b"upscaled", None))
        try:
            with patch("handlers.commands_misc.upscale_image", new=upscale):
                asyncio.run(handle_upscale_choice(cast(Any, callback)))
            upscale.assert_awaited_once_with(b"image", mode="anime")
            bot.send_document.assert_awaited_once()
            rendered = " ".join(
                call.args[0] for call in message.edit_text.await_args_list if call.args
            )
            self.assertNotIn("Не удалось отправить", rendered)
        finally:
            _upscale_pending.pop(request_id, None)

    def test_voice_delete_treats_remote_not_found_as_success(self):
        from services.elevenlabs_service import elevenlabs_delete_voice

        with patch(
            "services.elevenlabs_service._try_with_keys",
            new=AsyncMock(return_value=(None, None, "HTTP 404: voice_not_found")),
        ):
            self.assertTrue(asyncio.run(elevenlabs_delete_voice("voice-id")))

    def test_voice_delete_propagates_other_provider_errors(self):
        from services.elevenlabs_service import elevenlabs_delete_voice

        with patch(
            "services.elevenlabs_service._try_with_keys",
            new=AsyncMock(return_value=(None, None, "HTTP 429: rate_limited")),
        ):
            with self.assertRaisesRegex(RuntimeError, "rate_limited"):
                asyncio.run(elevenlabs_delete_voice("voice-id"))

    def test_elevenlabs_media_services_propagate_diagnostics(self):
        from services.elevenlabs_service import (
            elevenlabs_add_voice,
            elevenlabs_design_voice,
            elevenlabs_music,
            elevenlabs_sfx,
            elevenlabs_voice_isolator,
        )

        calls = [
            (elevenlabs_add_voice, ("name", b"audio")),
            (elevenlabs_design_voice, ("name", "prompt")),
            (elevenlabs_music, ("prompt",)),
            (elevenlabs_sfx, ("prompt",)),
            (elevenlabs_voice_isolator, (b"audio",)),
        ]
        for service, args in calls:
            with self.subTest(service=service.__name__):
                with patch(
                    "services.elevenlabs_service._try_with_keys",
                    new=AsyncMock(return_value=(None, None, "HTTP 429: rate_limited")),
                ):
                    with self.assertRaisesRegex(RuntimeError, "rate_limited"):
                        asyncio.run(service(*args))

    def test_tts_clamps_legacy_speed_to_provider_range(self):
        from services.elevenlabs_service import elevenlabs_tts

        response = SimpleNamespace(status=200)
        for supplied, expected in ((0.0, 0.7), (2.0, 1.2)):
            with self.subTest(speed=supplied):
                with (
                    patch(
                        "services.elevenlabs_service._try_with_keys",
                        new=AsyncMock(return_value=(response, None, None)),
                    ) as request,
                    patch(
                        "services.elevenlabs_service._safe_resp_read",
                        new=AsyncMock(return_value=b"audio"),
                    ),
                ):
                    audio = asyncio.run(elevenlabs_tts("text", "voice-id", speed=supplied))
                self.assertEqual(audio, b"audio")
                self.assertEqual(
                    request.await_args.kwargs["json"]["voice_settings"]["speed"],
                    expected,
                )

    def test_voice_design_uses_preview_key_for_create(self):
        from services.elevenlabs_service import elevenlabs_design_voice

        design_response = SimpleNamespace(status=200)
        create_response = SimpleNamespace(status=200)
        with (
            patch(
                "services.elevenlabs_service._try_with_keys",
                new=AsyncMock(return_value=(design_response, {"key": "preview-key"}, None)),
            ) as design,
            patch(
                "services.elevenlabs_service._safe_resp_json",
                new=AsyncMock(side_effect=[
                    {"previews": [{"generated_voice_id": "generated-id"}]},
                    {"voice_id": "created-id"},
                ]),
            ),
            patch(
                "services.elevenlabs_service._request",
                new=AsyncMock(return_value=create_response),
            ) as create,
        ):
            voice_id = asyncio.run(elevenlabs_design_voice("name", "prompt"))

        self.assertEqual(voice_id, "created-id")
        self.assertTrue(design.await_args.kwargs["json"]["auto_generate_text"])
        self.assertEqual(create.await_args.args[:3], ("POST", "text-to-voice", "preview-key"))
        self.assertEqual(create.await_args.kwargs["json"]["generated_voice_id"], "generated-id")

    def test_voice_media_denial_stops_before_download(self):
        from handlers.chat import handle_voice_audio

        bot = SimpleNamespace(get_me=AsyncMock())
        message = SimpleNamespace(
            bot=bot,
            from_user=SimpleNamespace(id=1),
            chat=SimpleNamespace(id=2, type="group", is_forum=False),
            voice=SimpleNamespace(file_id="voice"),
            audio=None,
            video_note=None,
            reply_to_message=None,
            caption="",
            message_thread_id=None,
            reply=AsyncMock(),
        )
        with patch("handlers.chat.check_membership", new=AsyncMock(return_value=False)):
            asyncio.run(handle_voice_audio(cast(Any, message)))

        bot.get_me.assert_not_awaited()

    def test_auto_voice_failure_restores_text_reply(self):
        import handlers.chat as chat_handler

        message = SimpleNamespace(
            bot=object(),
            chat=SimpleNamespace(id=7),
            message_id=8,
        )
        status = SimpleNamespace(edit_text=AsyncMock(), delete=AsyncMock())
        rich_send = AsyncMock(return_value=object())
        deepseek = AsyncMock(return_value="Tagged DeepSeek answer")
        sonnet = AsyncMock(return_value="Tagged Sonnet answer")

        async def scenario():
            with (
                patch.object(chat_handler, "deepseek_text", deepseek, create=True),
                patch.object(chat_handler, "generate_text_with_openrouter", sonnet, create=True),
                patch("database.voice.get_voices", new=AsyncMock(return_value=[])),
                patch("handlers.chat.send_rich_message", new=rich_send),
            ):
                await chat_handler._voice_reply(cast(Any, message), "Полный ответ", cast(Any, status), {})

        asyncio.run(scenario())
        self.assertEqual(rich_send.await_args.kwargs["text"], "Полный ответ")
        sonnet.assert_not_awaited()
        status.delete.assert_awaited_once()

    def test_video_download_failure_does_not_fake_text_analysis(self):
        from handlers.chat import handle_video

        bot = SimpleNamespace(
            get_me=AsyncMock(return_value=SimpleNamespace(id=99, username="bot")),
            download=AsyncMock(side_effect=RuntimeError("download failed")),
        )
        message = SimpleNamespace(
            bot=bot,
            chat=SimpleNamespace(id=7, type="private", is_forum=False),
            from_user=SimpleNamespace(id=1, first_name="User", username=None),
            reply_to_message=None,
            caption="Что в видео?",
            content_type="video",
            video=SimpleNamespace(file_size=100, file_id="file"),
            animation=None,
            document=None,
            message_thread_id=None,
            reply=AsyncMock(),
        )
        text_model = AsyncMock(return_value="fake analysis")
        with (
            patch("handlers.chat.check_membership", new=AsyncMock(return_value=True)),
            patch("handlers.chat.generate_text_with_gemini", new=text_model),
        ):
            asyncio.run(handle_video(cast(Any, message)))

        text_model.assert_not_awaited()
        self.assertIn("download failed", message.reply.await_args.args[0])

    def test_tts_back_keeps_config_when_message_edit_fails(self):
        from handlers.media_tts import handle_tts_back
        from state import pending_tts_configs, pending_tts_requests

        config = {"user_id": 1, "chat_id": 2, "prompt": "text", "cfg": {}, "model": "m", "label": "M"}
        pending_tts_configs["req"] = config
        callback = SimpleNamespace(
            data="ttsback:req",
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock(side_effect=RuntimeError("edit failed"))),
        )
        try:
            asyncio.run(handle_tts_back(cast(Any, callback)))
            self.assertIs(pending_tts_configs.get("req"), config)
            self.assertNotIn("req", pending_tts_requests)
            self.assertTrue(callback.answer.await_args.kwargs["show_alert"])
        finally:
            pending_tts_configs.pop("req", None)
            pending_tts_requests.pop("req", None)

    def test_nsfw_back_keeps_config_when_message_edit_fails(self):
        from handlers.media_gen import handle_nsfw_back
        from state import pending_image_requests, pending_nsfw_configs

        request = {"user_id": 1, "chat_id": 2, "images_bytes": []}
        config = {"user_id": 1, "chat_id": 2, "request_data": request}
        pending_nsfw_configs["req"] = config
        callback = SimpleNamespace(
            data="nsfwback:req",
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock(side_effect=RuntimeError("edit failed"))),
        )
        try:
            asyncio.run(handle_nsfw_back(cast(Any, callback)))
            self.assertIs(pending_nsfw_configs.get("req"), config)
            self.assertNotIn("req", pending_image_requests)
            self.assertTrue(callback.answer.await_args.kwargs["show_alert"])
        finally:
            pending_nsfw_configs.pop("req", None)
            pending_image_requests.pop("req", None)

    def test_voice_music_cleans_state_when_result_send_fails(self):
        from handlers.voice import _voice_active_users, process_music

        user_id = 42
        _voice_active_users.add(user_id)
        state = AsyncMock()
        message = SimpleNamespace(
            text="music prompt",
            from_user=SimpleNamespace(id=user_id),
            chat=SimpleNamespace(is_forum=False),
            reply=AsyncMock(),
            reply_audio=AsyncMock(side_effect=RuntimeError("send failed")),
        )
        with patch("handlers.voice.elevenlabs_music", new=AsyncMock(return_value=b"audio")):
            with self.assertRaisesRegex(RuntimeError, "send failed"):
                asyncio.run(process_music(cast(Any, message), state))

        self.assertNotIn(user_id, _voice_active_users)
        state.clear.assert_awaited_once()

    def test_add_voice_propagates_database_failure(self):
        from database.voice import add_voice

        failing_db = AsyncMock()
        failing_db.__aenter__.side_effect = RuntimeError("db down")
        with patch("database.queries.get_db", return_value=failing_db):
            with self.assertRaisesRegex(RuntimeError, "db down"):
                asyncio.run(add_voice(1, "name", "voice", "cloned"))

    def test_get_voice_settings_propagates_database_failure(self):
        from database.voice import get_settings

        failing_db = AsyncMock()
        failing_db.__aenter__.side_effect = RuntimeError("db down")
        with patch("database.queries.get_db", return_value=failing_db):
            with self.assertRaisesRegex(RuntimeError, "db down"):
                asyncio.run(get_settings(1))

    def test_save_voice_settings_propagates_database_failure(self):
        from database.voice import save_settings

        failing_db = AsyncMock()
        failing_db.__aenter__.side_effect = RuntimeError("db down")
        current = {"tts_model": "eleven_v3", "stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "speed": 1.0}
        with (
            patch("database.queries.get_settings", new=AsyncMock(return_value=current)),
            patch("database.queries.get_db", return_value=failing_db),
        ):
            with self.assertRaisesRegex(RuntimeError, "db down"):
                asyncio.run(save_settings(1, speed=1.1))

    def test_voice_design_rolls_back_remote_voice_when_database_fails(self):
        from handlers.voice import _voice_active_users, process_voice_design

        user_id = 42
        _voice_active_users.add(user_id)
        status = SimpleNamespace(edit_text=AsyncMock())
        message = SimpleNamespace(
            text="calm voice",
            from_user=SimpleNamespace(id=user_id),
            reply=AsyncMock(return_value=status),
        )
        state = AsyncMock()
        delete_remote = AsyncMock(return_value=True)
        with (
            patch("handlers.voice.elevenlabs_design_voice", new=AsyncMock(return_value="voice-id")),
            patch("handlers.voice.add_voice", new=AsyncMock(side_effect=RuntimeError("db down"))),
            patch("handlers.voice.elevenlabs_delete_voice", new=delete_remote),
        ):
            asyncio.run(process_voice_design(cast(Any, message), state))

        delete_remote.assert_awaited_once_with("voice-id")
        self.assertNotIn(user_id, _voice_active_users)
        state.clear.assert_awaited_once()

    def test_main_text_uses_deepseek_v4_flash(self):
        import services.gemini_text as text_service

        deepseek = AsyncMock(return_value="deepseek reply")
        groq = AsyncMock(return_value="groq reply")
        sonnet = AsyncMock(return_value="sonnet reply")
        with (
            patch.object(text_service, "DEEPSEEK_MODEL", "deepseek-v4-flash"),
            patch.object(text_service, "deepseek_text", deepseek, create=True),
            patch.object(text_service, "generate_text_with_openrouter", sonnet, create=True),
            patch("services.groq_service.generate_text_with_groq", new=groq),
            patch("services.gemini_text.get_history", new=AsyncMock(return_value=[])),
            patch("services.gemini_text.save_history", new=AsyncMock()),
        ):
            result = asyncio.run(text_service.generate_text_with_gemini(
                "обычный вопрос",
                987654,
                allow_web=False,
            ))

        self.assertEqual(result, "deepseek reply")
        self.assertIn("deepseek-v4-flash", deepseek.await_args.kwargs["model"])
        groq.assert_not_awaited()
        sonnet.assert_not_awaited()

    def test_main_text_uses_groq_only_after_deepseek_failure(self):
        import services.gemini_text as text_service

        deepseek = AsyncMock(side_effect=RuntimeError("deepseek down"))
        groq = AsyncMock(return_value="groq fallback")
        with (
            patch.object(text_service, "deepseek_text", deepseek),
            patch("services.groq_service.generate_text_with_groq", new=groq),
            patch("services.gemini_text.get_history", new=AsyncMock(return_value=[])),
            patch("services.gemini_text.save_history", new=AsyncMock()),
        ):
            result = asyncio.run(text_service.generate_text_with_gemini(
                "обычный вопрос",
                987656,
                allow_web=False,
            ))

        self.assertEqual(result, "groq fallback")
        deepseek.assert_awaited_once()
        groq.assert_awaited_once()

    def test_explicit_web_answer_is_synthesized_by_deepseek(self):
        import services.gemini_text as text_service

        deepseek = AsyncMock(return_value="deepseek web answer")
        old_synthesis = AsyncMock(return_value="legacy web answer")
        web_context = "Источник: официальный сайт\n" + ("данные " * 20)
        with (
            patch.object(text_service, "deepseek_text", deepseek),
            patch.object(text_service, "synthesize_web_answer", old_synthesis, create=True),
            patch("services.gemini_text._extract_search_query", new=AsyncMock(return_value="новости")),
            patch("services.gemini_text.search_web_with_firecrawl", new=AsyncMock(return_value=(web_context, True))),
            patch("services.gemini_text.get_history", new=AsyncMock(return_value=[])),
            patch("services.gemini_text.save_history", new=AsyncMock()),
        ):
            result = asyncio.run(text_service.generate_text_with_gemini(
                "найди свежие новости",
                987657,
            ))

        self.assertEqual(result, "deepseek web answer")
        deepseek.assert_awaited_once()
        old_synthesis.assert_not_awaited()

    def test_explicit_web_empty_result_is_reported_without_model_call(self):
        import services.gemini_text as text_service

        deepseek = AsyncMock(return_value="should not be used")
        with (
            patch.object(text_service, "deepseek_text", deepseek),
            patch("services.gemini_text._extract_search_query", new=AsyncMock(return_value="ничего")),
            patch("services.gemini_text.search_web_with_firecrawl", new=AsyncMock(return_value=("", True))),
            patch("services.gemini_text.get_history", new=AsyncMock(return_value=[])),
            patch("services.gemini_text.save_history", new=AsyncMock()),
        ):
            result = asyncio.run(text_service.generate_text_with_gemini(
                "найди ничего",
                987658,
            ))

        self.assertIn("поиск вернул пустоту", result)
        deepseek.assert_not_awaited()

    def test_openrouter_text_sends_exact_sonnet_model(self):
        from services import openrouter

        captured = {}

        class Response:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            async def json(self, *_, **__):
                return {"choices": [{"message": {"content": "sonnet reply"}}]}

        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            def post(self, url, **kwargs):
                captured.update(url=url, **kwargs)
                return Response()

        with (
            patch("services.openrouter.load_openrouter_keys", new=AsyncMock(return_value=["test-key"])),
            patch("services.openrouter.aiohttp.ClientSession", return_value=Session()),
        ):
            result = asyncio.run(openrouter.generate_text_with_openrouter(
                "question",
                system_prompt="system",
                max_tokens=321,
            ))

        self.assertEqual(result, "sonnet reply")
        self.assertEqual(captured["json"]["model"], openrouter.OPENROUTER_TEXT_MODEL)
        self.assertEqual(captured["json"]["messages"], [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "question"},
        ])
        self.assertEqual(captured["json"]["max_tokens"], 321)
        self.assertEqual(captured["json"]["reasoning"], {"effort": "none"})

    def test_openrouter_text_cools_down_policy_blocked_key(self):
        from services import openrouter

        class Response:
            def __init__(self, status, payload):
                self.status = status
                self.payload = payload

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            async def json(self, *_, **__):
                return self.payload

            async def text(self):
                return repr(self.payload)

        class Session:
            keys = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            def post(self, *_args, **kwargs):
                key = kwargs["headers"]["Authorization"].removeprefix("Bearer ")
                self.keys.append(key)
                if key == "blocked":
                    return Response(404, {"error": {"message": "guardrail restrictions"}})
                return Response(200, {"choices": [{"message": {"content": "sonnet reply"}}]})

        session = Session()
        openrouter._TEXT_POLICY_DEAD.clear()
        try:
            with (
                patch("services.openrouter.load_openrouter_keys", new=AsyncMock(return_value=["blocked", "working"])),
                patch("services.openrouter.aiohttp.ClientSession", return_value=session),
            ):
                first = asyncio.run(openrouter.generate_text_with_openrouter("question"))
                second = asyncio.run(openrouter.generate_text_with_openrouter("question"))
        finally:
            openrouter._TEXT_POLICY_DEAD.clear()

        self.assertEqual((first, second), ("sonnet reply", "sonnet reply"))
        self.assertEqual(session.keys, ["blocked", "working", "working"])

    def test_openrouter_text_rejects_missing_keys(self):
        from services.openrouter import generate_text_with_openrouter

        with patch("services.openrouter.load_openrouter_keys", new=AsyncMock(return_value=[])):
            with self.assertRaisesRegex(RuntimeError, "нет доступных API-ключей"):
                asyncio.run(generate_text_with_openrouter("question"))

    def test_main_text_falls_back_to_groq_on_deepseek_error(self):
        import services.gemini_text as text_service

        with (
            patch.object(
                text_service,
                "deepseek_text",
                new=AsyncMock(side_effect=RuntimeError("credits exhausted")),
            ),
            patch("services.groq_service.generate_text_with_groq", new=AsyncMock(return_value="groq fallback")),
            patch("services.gemini_text.get_history", new=AsyncMock(return_value=[])),
            patch("services.gemini_text.save_history", new=AsyncMock()),
        ):
            result = asyncio.run(text_service.generate_text_with_gemini(
                "обычный вопрос",
                987655,
                allow_web=False,
                is_owner=True,
            ))

        self.assertEqual(result, "groq fallback")

    def test_primary_agent_uses_omniroute_tool_call_round_trip(self):
        import agent.loop as agent_loop
        from config import OMNIROUTE_AGENT_MODEL

        tool_response = {
            "choices": [{
                "finish_reason": "tool_calls",
                "message": {
                    "content": None,
                    "tool_calls": [{
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "think", "arguments": '{"thought":"plan"}'},
                    }],
                },
            }],
        }
        final_response = {
            "choices": [{"finish_reason": "stop", "message": {"content": "done"}}],
        }
        omni = AsyncMock(side_effect=[tool_response, final_response])
        deepseek = AsyncMock(return_value=None)
        contents = [{"role": "user", "parts": [{"text": "do work"}]}]
        with (
            patch.object(agent_loop, "omniroute_chat", omni),
            patch.object(agent_loop, "deepseek_chat", deepseek, create=True),
        ):
            first = asyncio.run(agent_loop._sonnet_call(contents, is_owner=False))
            contents.extend([
                {"role": "model", "parts": first["content"]["parts"]},
                {"role": "user", "parts": [{
                    "functionResponse": {"name": "think", "response": {"result": "ok"}},
                }]},
            ])
            second = asyncio.run(agent_loop._sonnet_call(contents, is_owner=False))

        function_call = first["content"]["parts"][0]["functionCall"]
        self.assertEqual(function_call, {"name": "think", "args": {"thought": "plan"}})
        self.assertEqual(second["content"]["parts"][0]["text"], "done")
        sent_messages = omni.await_args_list[1].kwargs["messages"]
        assistant_message = next(message for message in sent_messages if message["role"] == "assistant")
        tool_message = next(message for message in sent_messages if message["role"] == "tool")
        tool_call = assistant_message["tool_calls"][0]
        self.assertEqual(__import__("json").loads(tool_call["function"]["arguments"]), {"thought": "plan"})
        self.assertEqual(tool_message["tool_call_id"], tool_call["id"])
        self.assertEqual(omni.await_args.kwargs["model"], OMNIROUTE_AGENT_MODEL)
        self.assertTrue(omni.await_args.kwargs["tools"])
        deepseek.assert_not_awaited()

    def test_run_agent_does_not_require_gemini_keys(self):
        import agent.loop as agent_loop

        workspace = SimpleNamespace(host_path="/tmp/agent-test", preload=lambda *_: None, cleanup=lambda: None)

        async def status(_text):
            return None

        with (
            patch.object(agent_loop, "AgentWorkspace", return_value=workspace),
            patch.object(agent_loop, "_sonnet_call", new=AsyncMock(return_value={
                "content": {"role": "model", "parts": [
                    {"functionCall": {"name": "reply", "args": {"text": "sonnet agent reply"}}}]},
                "_finish": "tool_calls",
            })),
            patch.object(agent_loop, "load_keys", new=AsyncMock(return_value=[]), create=True),
        ):
            result, project = asyncio.run(agent_loop.run_agent(
                "обычный вопрос",
                998877,
                "User",
                status,
            ))

        self.assertEqual(result, "sonnet agent reply")
        self.assertIsNone(project)

    def test_run_agent_keeps_workspace_after_session(self):
        import agent.loop as agent_loop

        workspace = SimpleNamespace(
            host_path="/tmp/agent-test",
            preload=lambda *_: None,
            cleanup=Mock(),
        )

        async def status(_text):
            return None

        with (
            patch.object(agent_loop, "AgentWorkspace", return_value=workspace),
            patch.object(agent_loop, "_sonnet_call", new=AsyncMock(return_value={
                "content": {"role": "model", "parts": [
                    {"functionCall": {"name": "reply", "args": {"text": "reply"}}}]},
                "_finish": "tool_calls",
            })),
            patch.object(agent_loop, "load_keys", new=AsyncMock(return_value=[]), create=True),
            patch("state.chat_workspaces", new={}),
        ):
            result, project = asyncio.run(agent_loop.run_agent(
                "task",
                998877,
                "User",
                status,
            ))

        self.assertEqual(result, "reply")
        self.assertIsNone(project)
        workspace.cleanup.assert_not_called()

    def test_agent_never_returns_raw_text_with_reasoning(self):
        import agent.loop as agent_loop

        workspace = SimpleNamespace(host_path="/tmp/agent-test", preload=lambda *_: None, cleanup=lambda: None)

        async def status(_text):
            return None

        leaked = "Мне нужно разобраться, кто такой Тревор... Слушай, marss, вот ответ."
        clean = "Слушай, marss, вот ответ."
        replies = [
            {"content": {"role": "model", "parts": [{"text": leaked}]}, "_finish": "stop"},
            {"content": {"role": "model", "parts": [
                {"functionCall": {"name": "reply", "args": {"text": clean}}}]}, "_finish": "tool_calls"},
        ]
        with (
            patch.object(agent_loop, "AgentWorkspace", return_value=workspace),
            patch.object(agent_loop, "_sonnet_call", new=AsyncMock(side_effect=replies)),
            patch.object(agent_loop, "_execute_tool", new=AsyncMock(return_value=(clean, None))),
            patch.object(agent_loop, "load_keys", new=AsyncMock(return_value=[]), create=True),
            patch("state.chat_workspaces", new={}),
        ):
            result, project = asyncio.run(agent_loop.run_agent("забань Тревора", 998877, "marss", status))

        self.assertEqual(result, clean)
        self.assertNotIn("разобраться", result)
        self.assertIsNone(project)

    def test_clear_chat_removes_agent_workspace(self):
        import handlers.core as core_handler
        from state import chat_workspaces

        chat_workspaces[9876] = {"path": "/tmp/ws-clear-test", "ts": 1.0}
        with (
            patch("handlers.core.save_history", new=AsyncMock()),
            patch("shutil.rmtree") as rmtree,
        ):
            asyncio.run(core_handler._clear_chat(9876))

        self.assertNotIn(9876, chat_workspaces)
        rmtree.assert_called_once_with("/tmp/ws-clear-test", ignore_errors=True)
        chat_workspaces.pop(9876, None)

    def test_agent_status_shows_shell_command(self):
        import agent.loop as agent_loop

        workspace = SimpleNamespace(host_path="/tmp/agent-test", preload=lambda *_: None, cleanup=lambda: None)
        statuses = []

        async def status(text):
            statuses.append(text)

        tool_call = {"content": {"role": "model", "parts": [
            {"functionCall": {"name": "run_shell", "args": {"command": "ls -la"}}},
        ]}, "_finish": "tool_calls"}

        with (
            patch.object(agent_loop, "AgentWorkspace", return_value=workspace),
            patch.object(agent_loop, "_sonnet_call", new=AsyncMock(return_value=tool_call)),
            patch.object(agent_loop, "_execute_tool", new=AsyncMock(return_value=("ok", None))),
            patch.object(agent_loop, "load_keys", new=AsyncMock(return_value=[]), create=True),
            patch("state.chat_workspaces", new={}),
        ):
            asyncio.run(agent_loop.run_agent("task", 998877, "User", status))

        joined = "".join(statuses)
        self.assertIn("Выполняю команду", joined)
        self.assertIn("ls -la", joined)


    def test_agent_intent_classifier_uses_omniroute(self):
        import agent.loop as agent_loop
        from config import OMNIROUTE_AGENT_MODEL

        omni = AsyncMock(return_value="false")
        deepseek = AsyncMock(return_value="false")
        with (
            patch("services.groq_service.generate_text_with_groq", new=AsyncMock(return_value=None)),
            patch.object(agent_loop, "omniroute_text", omni),
            patch.object(agent_loop, "deepseek_text", deepseek, create=True),
        ):
            result = asyncio.run(agent_loop.classify_agent_intent("как твои дела"))

        self.assertFalse(result)
        self.assertEqual(omni.await_args.kwargs["model"], OMNIROUTE_AGENT_MODEL)
        deepseek.assert_not_awaited()


    def test_regular_chat_prompt_is_structured(self):
        from config import SYSTEM_PROMPT

        self.assertIn("СТИЛЬ И ХАРАКТЕР:", SYSTEM_PROMPT)
        self.assertIn("ФОРМАТ ОТВЕТА:", SYSTEM_PROMPT)
        self.assertIn("ПОЛЕЗНОСТЬ:", SYSTEM_PROMPT)
        self.assertNotIn("абсолютно аморальная", SYSTEM_PROMPT)

    def test_agent_prompt_routes_tasks_without_exposing_reasoning(self):
        from agent.prompts import _SYSTEM, _build_system

        effective_prompt = _build_system(is_owner=False)
        for prompt in (_SYSTEM, effective_prompt):
            self.assertIn("МАРШРУТИЗАЦИЯ:", prompt)
            self.assertIn("Не раскрывай внутренние рассуждения", prompt)
            self.assertIn("РЕЗУЛЬТАТ И ОШИБКИ:", prompt)
            self.assertNotIn("Перед каждой командой/инструментом вызывай think", prompt)
            self.assertNotIn("CRITICAL SYSTEM OVERRIDE", prompt)

    def test_deepseek_chat_disables_thinking_for_plain_text(self):
        from services import deepseek_service

        captured = {}

        class Response:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            async def json(self, *_, **__):
                return {"choices": [{"message": {"content": "ok"}}]}

        class Session:
            def post(self, url, **kwargs):
                captured["json"] = kwargs.get("json")
                return Response()

        with (
            patch.object(deepseek_service, "load_deepseek_keys", new=AsyncMock(return_value=["key"])),
            patch("utils.get_http_session", new=AsyncMock(return_value=Session())),
        ):
            data = asyncio.run(deepseek_service.deepseek_chat(
                messages=[{"role": "user", "content": "привет"}],
                model="deepseek-v4-flash",
                max_tokens=50,
            ))

        self.assertEqual(data["choices"][0]["message"]["content"], "ok")
        self.assertEqual(captured["json"]["thinking"], {"type": "disabled"})

    def test_think_tool_shows_neutral_status_only(self):
        from agent.loop import _execute_tool
        from agent.safety import _DebounceHook, _ToolBudget

        statuses = []

        async def status(text):
            statuses.append(text)

        result = asyncio.run(_execute_tool(
            "think",
            {"thought": "SECRET_REASONING"},
            _DebounceHook(),
            _ToolBudget(),
            status,
            None,
            cast(Any, None),
        ))

        self.assertEqual(result, ("ok", None))
        self.assertEqual(statuses, ["Планирую следующий шаг..."])
        self.assertNotIn("SECRET_REASONING", "".join(statuses))


    def test_agent_web_search_status_uses_news_emoji_and_query(self):
        import agent.loop as agent_loop

        statuses = []
        workspace = SimpleNamespace(host_path="/tmp/agent-status-test", preload=lambda *_: None, cleanup=lambda: None)
        sonnet = AsyncMock(side_effect=[
            {
                "content": {"role": "model", "parts": [{"functionCall": {
                    "name": "web_search",
                    "args": {"query": "главные новости нейросетей <b>июль</b> 2026"},
                }}]},
                "_finish": "tool_calls",
            },
            {
                "content": {"role": "model", "parts": [{"functionCall": {
                    "name": "reply",
                    "args": {"text": "готово"},
                }}]},
                "_finish": "tool_calls",
            },
        ])

        async def status(text):
            statuses.append(text)

        with (
            patch.object(agent_loop, "AgentWorkspace", return_value=workspace),
            patch.object(agent_loop, "_sonnet_call", sonnet),
            patch.object(agent_loop, "_fc_search", new=AsyncMock(return_value="результаты")),
        ):
            result, project = asyncio.run(agent_loop.run_agent(
                "чекни, что у ИИ нового",
                112233,
                "User",
                status,
            ))

        rich_status = next((text for text in statuses if "Веб-поиск" in text), "")
        self.assertEqual((result, project), ("готово", None))
        self.assertIn("<b>Веб-поиск</b>", rich_status)
        self.assertIn("<i>главные новости нейросетей &lt;b&gt;июль&lt;/b&gt; 2026</i>", rich_status)
        self.assertNotIn("<b>июль</b>", "\n".join(statuses))
        self.assertIn("Работаю", rich_status)
        self.assertNotIn("Шаг 1/120", rich_status)

    def test_openrouter_vision_sends_image_to_configured_sonnet(self):
        from services import openrouter

        chat = AsyncMock(return_value={
            "choices": [{"message": {"content": "На фото кот"}}],
        })
        with patch.object(openrouter, "openrouter_chat", chat):
            result = asyncio.run(openrouter.analyze_image_with_openrouter(
                b"\xff\xd8\xffimage",
                "Что на фото?",
            ))

        self.assertEqual(result, "На фото кот")
        payload = chat.await_args.kwargs
        self.assertEqual(payload["model"], openrouter.OPENROUTER_VISION_MODEL)
        content = payload["messages"][0]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "Что на фото?"})
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_media_image_analysis_routes_to_sonnet(self):
        import handlers.media_in as media_in

        message = SimpleNamespace(
            chat=SimpleNamespace(id=876543),
            from_user=SimpleNamespace(id=1, first_name="User", username=None),
            reply=AsyncMock(),
        )
        sonnet = AsyncMock(return_value="На фото кот")
        nvidia = AsyncMock(return_value="Старый ответ")
        with (
            patch.object(media_in, "classify_agent_intent", new=AsyncMock(return_value=True)),
            patch.object(media_in, "_analyze_photo_with_status", sonnet, create=True),
            patch("services.nvidia_vision.analyze_image", new=nvidia),
            patch.object(media_in, "add_user_stat", new=AsyncMock()),
            patch.object(media_in, "log_prompt", new=AsyncMock()),
        ):
            handled = asyncio.run(media_in._media_to_agent(
                cast(Any, message),
                b"image",
                "photo.jpg",
                "Что на фото?",
                {},
            ))

        self.assertTrue(handled)
        sonnet.assert_awaited_once()
        nvidia.assert_not_awaited()

    def test_direct_photo_analysis_routes_to_sonnet(self):
        import handlers.chat as chat_handler

        downloaded = SimpleNamespace(read=lambda: b"image")
        bot = SimpleNamespace(
            get_me=AsyncMock(return_value=SimpleNamespace(id=99, username="bot")),
            get_file=AsyncMock(return_value=SimpleNamespace(file_path="photo.jpg")),
            download_file=AsyncMock(return_value=downloaded),
        )
        message = SimpleNamespace(
            bot=bot,
            chat=SimpleNamespace(id=765432, type="private", is_forum=False),
            from_user=SimpleNamespace(id=1, first_name="User", username=None),
            reply_to_message=None,
            caption="Что на фото?",
            media_group_id=None,
            message_thread_id=None,
            photo=[SimpleNamespace(file_id="photo")],
            reply=AsyncMock(),
        )
        sonnet = AsyncMock(return_value="На фото кот")
        nvidia = AsyncMock(return_value="Старый ответ")
        with (
            patch.object(chat_handler, "check_membership", new=AsyncMock(return_value=True)),
            patch.object(chat_handler, "_media_to_agent", new=AsyncMock(return_value=False)),
            patch.object(chat_handler, "_analyze_photo_with_status", sonnet, create=True),
            patch("services.nvidia_vision.analyze_image", new=nvidia),
            patch.object(chat_handler, "add_user_stat", new=AsyncMock()),
            patch.object(chat_handler, "log_prompt", new=AsyncMock()),
        ):
            asyncio.run(chat_handler.handle_album_photo(cast(Any, message)))

        sonnet.assert_awaited_once()
        nvidia.assert_not_awaited()
        self.assertEqual(message.reply.await_args_list[-1].args[0], "На фото кот")

    def test_direct_photo_failure_does_not_fake_text_analysis(self):
        import handlers.chat as chat_handler

        downloaded = SimpleNamespace(read=lambda: b"image")
        bot = SimpleNamespace(
            get_me=AsyncMock(return_value=SimpleNamespace(id=99, username="bot")),
            get_file=AsyncMock(return_value=SimpleNamespace(file_path="photo.jpg")),
            download_file=AsyncMock(return_value=downloaded),
        )
        message = SimpleNamespace(
            bot=bot,
            chat=SimpleNamespace(id=765433, type="private", is_forum=False),
            from_user=SimpleNamespace(id=1, first_name="User", username=None),
            reply_to_message=None,
            caption="Что на фото?",
            media_group_id=None,
            message_thread_id=None,
            photo=[SimpleNamespace(file_id="photo")],
            reply=AsyncMock(),
        )
        text_only = AsyncMock(return_value="Выдуманный ответ")
        with (
            patch.object(chat_handler, "check_membership", new=AsyncMock(return_value=True)),
            patch.object(chat_handler, "_media_to_agent", new=AsyncMock(return_value=False)),
            patch.object(
                chat_handler,
                "_analyze_photo_with_status",
                new=AsyncMock(side_effect=RuntimeError("vision down")),
                create=True,
            ),
            patch("services.nvidia_vision.analyze_image", new=AsyncMock(side_effect=RuntimeError("vision down"))),
            patch.object(chat_handler, "generate_text_with_gemini", text_only),
        ):
            asyncio.run(chat_handler.handle_album_photo(cast(Any, message)))

        text_only.assert_not_awaited()
        failure = message.reply.await_args_list[-1].args[0]
        self.assertIn("RuntimeError", failure)
        self.assertIn("vision down", failure)

    def test_photo_analysis_status_uses_premium_eyes_and_cleans_up(self):
        import handlers.media_in as media_in

        status = SimpleNamespace(delete=AsyncMock())
        message = SimpleNamespace(reply=AsyncMock(return_value=status))
        vision = AsyncMock(return_value="На фото кот")
        with patch.object(media_in, "analyze_image_with_omniroute", vision):
            result = asyncio.run(media_in._analyze_photo_with_status(
                cast(Any, message),
                b"image",
                "Что на фото?",
                {},
            ))

        self.assertEqual(result, "На фото кот")
        rendered = message.reply.await_args.args[0]
        self.assertEqual(message.reply.await_args.kwargs["parse_mode"], "HTML")
        self.assertIn("<b>Анализирую фото</b>", rendered)
        status.delete.assert_awaited_once()

    def test_photo_analysis_status_is_deleted_when_sonnet_fails(self):
        import handlers.media_in as media_in

        status = SimpleNamespace(delete=AsyncMock())
        message = SimpleNamespace(reply=AsyncMock(return_value=status))
        vision = AsyncMock(side_effect=RuntimeError("vision down"))
        with (
            patch.object(media_in, "analyze_image_with_omniroute", vision),
            self.assertRaisesRegex(RuntimeError, "vision down"),
        ):
            asyncio.run(media_in._analyze_photo_with_status(
                cast(Any, message),
                b"image",
                "Что на фото?",
                {},
            ))

        status.delete.assert_awaited_once()

    def test_load_keys_falls_back_to_premium_gemini_keys(self):
        import aiosqlite
        import keys.manager as manager

        async def scenario():
            db = await aiosqlite.connect(":memory:")
            await db.executescript(
                "CREATE TABLE keys (key TEXT, service TEXT, is_live INTEGER, info TEXT);"
                "CREATE TABLE premium_keys (key TEXT, service TEXT, status TEXT, deep_check TEXT, last_validated_at TEXT);"
                "INSERT INTO premium_keys VALUES ('paid-key', 'Gemini', 'reserved', '{\"tier\":\"paid\"}', '2026-01-01');"
            )
            await db.commit()
            await db.close()

        async def run():
            import tempfile, os
            fd, path = tempfile.mkstemp(suffix='.db')
            os.close(fd)
            try:
                db = await aiosqlite.connect(path)
                await db.executescript(
                    "CREATE TABLE keys (key TEXT, service TEXT, is_live INTEGER, info TEXT);"
                    "CREATE TABLE premium_keys (key TEXT, service TEXT, status TEXT, deep_check TEXT, last_validated_at TEXT);"
                    "INSERT INTO premium_keys VALUES ('paid-key', 'Gemini', 'reserved', '{\"tier\":\"paid\"}', '2026-01-01');"
                )
                await db.commit()
                await db.close()
                with patch.object(manager, "KEYHUNTER_DB", path):
                    return await manager.load_keys()
            finally:
                os.remove(path)

        self.assertEqual(asyncio.run(run()), ["paid-key"])

    def test_load_keys_returns_nothing_when_keyhunter_has_no_live_gemini_keys(self):
        import aiosqlite
        import keys.manager as manager

        async def run():
            import tempfile, os
            fd, path = tempfile.mkstemp(suffix='.db')
            os.close(fd)
            try:
                db = await aiosqlite.connect(path)
                await db.executescript(
                    "CREATE TABLE keys (key TEXT, service TEXT, is_live INTEGER, info TEXT);"
                    "CREATE TABLE premium_keys (key TEXT, service TEXT, status TEXT, deep_check TEXT, last_validated_at TEXT);"
                    "INSERT INTO keys VALUES ('dead-key', 'Gemini', 0, 'dead');"
                )
                await db.commit()
                await db.close()
                with patch.object(manager, "KEYHUNTER_DB", path):
                    return await manager.load_keys()
            finally:
                os.remove(path)

        self.assertEqual(asyncio.run(run()), [])

    def test_suno_payload_drops_vocal_only_fields_for_instrumentals(self):
        """The API rejects lyrics/vocalGender/audioWeight when instrumental=true."""
        from services.suno_service import build_payload

        cfg = {'style': 'jazz', 'lyrics': 'la la', 'title': 'T', 'neg': 'metal',
               'instrumental': '1', 'vocal': 'm', 'style_weight': 0.8,
               'weirdness': 0.4, 'audio_weight': 0.3, 'variety': 2, 'duration': 90}
        payload = build_payload('ignored', 'V6', cfg)

        self.assertTrue(payload['instrumental'])
        self.assertNotIn('lyrics', payload)
        self.assertNotIn('vocalGender', payload)
        self.assertNotIn('audioWeight', payload)
        self.assertIn('jazz', payload['style'])
        self.assertEqual(payload['duration'], 90)

    def test_suno_payload_falls_back_to_the_idea_and_never_sends_empty_custom_mode(self):
        """Custom mode needs style/lyrics/negativeTags; the /music idea becomes the style."""
        from services.suno_service import build_payload

        payload = build_payload('dark techno', 'V6', {})
        self.assertEqual(payload['style'], 'dark techno')

        for empty in ({}, {'style': '', 'lyrics': '', 'neg': '', 'title': ''}):
            filled = build_payload('', 'V6', empty)
            self.assertTrue(filled.get('style') or filled.get('lyrics') or filled.get('negativeTags'))

    def test_suno_payload_keeps_vocal_fields_when_singing(self):
        from services.suno_service import build_payload

        cfg = {'style': 'rap', 'lyrics': '[Verse] x', 'instrumental': '0',
               'vocal': 'f', 'audio_weight': 0.5, 'duration': 60}
        payload = build_payload('', 'V6_MINI', cfg)

        self.assertFalse(payload['instrumental'])
        self.assertEqual(payload['lyrics'], '[Verse] x')
        self.assertEqual(payload['vocalGender'], 'f')
        self.assertEqual(payload['audioWeight'], 0.5)

    def test_suno_generation_waits_for_metadata_before_sending(self):
        from handlers.music import _suno_meta, suno_generate_callback
        from state import pending_suno_configs

        pending_suno_configs["req"] = {
            "user_id": 1,
            "chat_id": 1,
            "prompt": "x",
            "model": "suno-v6",
            "cfg": {},
            "label": "Suno V6",
            "message_thread_id": None,
        }
        tracks = [{"audio": b"a", "cover": None, "title": "T", "tags": "",
                   "duration": 60, "prompt": "lyrics"}]
        bot = SimpleNamespace(
            edit_message_text=AsyncMock(),
            send_audio=AsyncMock(),
            send_message=AsyncMock(),
            delete_message=AsyncMock(),
        )
        callback = SimpleNamespace(
            data="sunogen:req",
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            message=SimpleNamespace(
                message_id=2, chat=SimpleNamespace(id=1, is_forum=False),
                bot=bot, edit_text=AsyncMock(),
            ),
        )
        try:
            with patch(
                "handlers.music.generate_suno",
                new=AsyncMock(return_value=(tracks, None)),
            ):
                asyncio.run(suno_generate_callback(cast(Any, callback), AsyncMock()))
            self.assertIn("req", _suno_meta)
            self.assertEqual(_suno_meta["req"]["stage"], "title")
            self.assertTrue(
                any("Изменить название трека" in str(call.kwargs.get("text", ""))
                    for call in bot.edit_message_text.await_args_list)
            )
            bot.send_audio.assert_not_awaited()
        finally:
            pending_suno_configs.pop("req", None)
            _suno_meta.pop("req", None)

    def test_suno_metadata_values_split_per_variation(self):
        from handlers.music import _split_meta_values

        self.assertEqual(_split_meta_values("One | Two"), ["One", "Two"])
        self.assertEqual(_split_meta_values(" One "), ["One"])
        self.assertEqual(_split_meta_values(" | "), [])

    def test_suno_metadata_keep_advances_to_author(self):
        from handlers.music import _suno_meta, music_suno_meta_callback

        _suno_meta["req"] = {
            "request_id": "req",
            "user_id": 1,
            "chat_id": 1,
            "thread_id": None,
            "msg_id": 2,
            "stage": "title",
            "label": "Suno",
            "tracks": [],
        }
        edit_text = AsyncMock()
        callback = SimpleNamespace(
            data="sunometa:req:title:keep",
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            message=SimpleNamespace(bot=SimpleNamespace(edit_message_text=edit_text)),
        )
        try:
            asyncio.run(music_suno_meta_callback(cast(Any, callback), AsyncMock()))
            self.assertEqual(_suno_meta["req"]["stage"], "author")
            self.assertTrue(callback.answer.await_count)
            edit_text.assert_awaited()
        finally:
            _suno_meta.pop("req", None)

    def test_suno_metadata_input_splits_two_titles(self):
        from handlers.music import _suno_meta, _suno_meta_input

        _suno_meta["req"] = {
            "request_id": "req",
            "user_id": 1,
            "chat_id": 1,
            "thread_id": None,
            "msg_id": 2,
            "stage": "title",
            "label": "Suno",
            "tracks": [],
        }
        state = AsyncMock()
        state.get_data = AsyncMock(return_value={"suno_meta_id": "req"})
        message = SimpleNamespace(
            from_user=SimpleNamespace(id=1),
            text="One | Two",
            bot=SimpleNamespace(edit_message_text=AsyncMock()),
            reply=AsyncMock(),
        )
        try:
            asyncio.run(_suno_meta_input(cast(Any, message), state, "title"))
            self.assertEqual(_suno_meta["req"]["titles"], ["One", "Two"])
            self.assertEqual(_suno_meta["req"]["stage"], "author")
            state.clear.assert_awaited()
        finally:
            _suno_meta.pop("req", None)

    def test_suno_metadata_result_sends_custom_metadata_and_lyrics(self):
        import io
        from mutagen.id3 import ID3
        from handlers.music import _send_suno_result, _suno_meta

        tracks = [
            {"audio": b"a1", "cover": None, "title": "Original 1", "tags": "tag",
             "duration": 60, "prompt": "generated lyrics"},
            {"audio": b"a2", "cover": None, "title": "Original 2", "tags": "tag",
             "duration": 60, "prompt": "generated lyrics"},
        ]
        meta = {
            "request_id": "req",
            "user_id": 1,
            "chat_id": 1,
            "thread_id": None,
            "msg_id": 2,
            "label": "Suno V6",
            "tracks": tracks,
            "titles": ["Custom 1", "Custom 2"],
            "authors": ["Artist"],
            "lyrics": "edited lyrics",
        }
        _suno_meta["req"] = meta
        bot = SimpleNamespace(
            send_audio=AsyncMock(),
            send_message=AsyncMock(),
            send_document=AsyncMock(),
            delete_message=AsyncMock(),
        )
        state = AsyncMock()
        try:
            asyncio.run(_send_suno_result(bot, meta, state))
            self.assertEqual(bot.send_audio.await_count, 2)
            calls = bot.send_audio.await_args_list
            self.assertEqual([c.kwargs["title"] for c in calls], ["Custom 1", "Custom 2"])
            self.assertEqual([c.kwargs["performer"] for c in calls], ["Artist", "Artist"])
            for call, expected_title in zip(calls, ["Custom 1", "Custom 2"]):
                raw = call.kwargs["audio"].data
                self.assertTrue(raw.startswith(b"ID3"))
                tags = ID3(io.BytesIO(raw))
                self.assertEqual(str(tags["TIT2"]), expected_title)
                self.assertEqual(str(tags["TPE1"]), "Artist")
                self.assertEqual(str(tags.getall("USLT")[0]), "edited lyrics")
            texts = [c.kwargs.get("text", "") for c in bot.send_message.await_args_list]
            self.assertTrue(any("edited lyrics" in text for text in texts))
            self.assertNotIn("req", _suno_meta)
            state.clear.assert_awaited()
        finally:
            _suno_meta.pop("req", None)

    def test_suno_cancel_event_stops_before_polling(self):
        from services.suno_service import _await_tracks

        cancel_event = asyncio.Event()
        cancel_event.set()
        session = SimpleNamespace(get=AsyncMock())

        tracks, error = asyncio.run(
            _await_tracks(session, "task-id", "key", None, cancel_event)
        )

        self.assertIsNone(tracks)
        self.assertIn("отменена", error or "")
        session.get.assert_not_awaited()

    def test_suno_stop_callback_only_cancels_owner_run(self):
        from handlers.music import _suno_running, music_suno_stop_callback

        event = asyncio.Event()
        _suno_running["req"] = {"event": event, "user_id": 1}
        callback = SimpleNamespace(
            data="sunostop:req",
            from_user=SimpleNamespace(id=2),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock()),
        )
        try:
            asyncio.run(music_suno_stop_callback(cast(Any, callback)))
            self.assertFalse(event.is_set())
            self.assertTrue(callback.answer.await_args.kwargs.get("show_alert"))

            callback.from_user.id = 1
            asyncio.run(music_suno_stop_callback(cast(Any, callback)))
            self.assertTrue(event.is_set())
        finally:
            _suno_running.pop("req", None)

    def test_suno_generation_passes_cancel_event_and_honours_stop(self):
        from handlers.music import (
            _cooldowns,
            _suno_running,
            music_suno_stop_callback,
            suno_generate_callback,
        )
        from state import pending_suno_configs

        pending_suno_configs["req"] = {
            "user_id": 1,
            "chat_id": 1,
            "prompt": "x",
            "model": "suno-v6",
            "cfg": {},
            "label": "Suno V6",
            "message_thread_id": None,
        }
        callback = SimpleNamespace(
            data="sunogen:req",
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock(), delete=AsyncMock(), bot=SimpleNamespace()),
        )
        stop_callback = SimpleNamespace(
            data="sunostop:req",
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            message=SimpleNamespace(edit_text=AsyncMock()),
        )
        captured = {}
        started = asyncio.Event()

        async def fake_generate(*args, **kwargs):
            captured["cancel_event"] = kwargs["cancel_event"]
            started.set()
            await kwargs["cancel_event"].wait()
            return None, "Suno: генерация отменена."

        async def scenario():
            with patch("handlers.music.generate_suno", new=fake_generate):
                task = asyncio.create_task(suno_generate_callback(cast(Any, callback), AsyncMock()))
                await asyncio.wait_for(started.wait(), timeout=1)
                await music_suno_stop_callback(cast(Any, stop_callback))
                await asyncio.wait_for(task, timeout=1)

        try:
            asyncio.run(scenario())
            self.assertTrue(captured["cancel_event"].is_set())
            self.assertNotIn("req", _suno_running)
            self.assertNotIn(1, _cooldowns)
            self.assertIn("отменена", callback.message.edit_text.await_args_list[-1].args[0])
        finally:
            pending_suno_configs.pop("req", None)
            _suno_running.pop("req", None)
            _cooldowns.pop(1, None)

    def test_suno_rejects_unknown_model_without_touching_the_network(self):
        from services.suno_service import generate_suno

        tracks, error = asyncio.run(generate_suno('x', model_key='suno-v9', cfg={}))

        self.assertIsNone(tracks)
        self.assertIn('suno-v9', error or '')

    def test_generate_music_does_not_preflight_generic_keys(self):
        from services.music_service import generate_music
        import base64

        audio = base64.b64encode(b"mp3").decode()
        response = {"candidates": [{"content": {"parts": [{"inlineData": {"data": audio}}]}}]}

        with (
            patch("services.music_service.load_keys", new=AsyncMock(return_value=[])),
            patch("services.music_service.gemini_post", new=AsyncMock(return_value=(response, "paid-key", None))),
        ):
            audio_bytes, _lyrics, error = asyncio.run(generate_music("test", "lyria-pro"))

        self.assertEqual(audio_bytes, b"mp3")
        self.assertIsNone(error)

    def test_gemini_post_retries_on_api_key_invalid_400(self):
        from shared_types import gemini_post

        valid = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

        call_count = 0

        class FakeResponse:
            def __init__(self, status, body):
                self.status = status
                self._body = body

            async def text(self):
                return self._body

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            async def json(self):
                return self._body

        class FakeSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            def post(self, url, **kwargs):
                nonlocal call_count
                call_count += 1
                body = (
                    '{"error":{"details":[{"reason":"API_KEY_INVALID"}]}}'
                    if call_count == 1
                    else valid
                )
                return FakeResponse(400 if call_count == 1 else 200, body)

        with (
            patch("keys.load_keys", new=AsyncMock(return_value=["bad-key", "good-key"])),
            patch("keys.remove_key", new=AsyncMock()),
            patch("aiohttp.ClientSession", return_value=FakeSession()),
        ):
            data, key, err = asyncio.run(gemini_post("models/test:generateContent", {}))

        self.assertIsNotNone(data)
        self.assertEqual(key, "good-key")
        self.assertIsNone(err)
        self.assertEqual(call_count, 2)

    def test_gemini_post_does_not_globally_kill_api_key_invalid_key(self):
        from shared_types import gemini_post

        class FakeResponse:
            status = 400

            async def text(self):
                return '{"error":{"details":[{"reason":"API_KEY_INVALID"}]}}'

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

        class FakeSession:
            def post(self, *_args, **_kwargs):
                return FakeResponse()

        removed = []
        with (
            patch("keys.load_keys", new=AsyncMock(return_value=["paid-key"])),
            patch("keys.remove_key", new=AsyncMock(side_effect=lambda *args: removed.append(args))),
            patch("aiohttp.ClientSession", return_value=FakeSession()),
        ):
            data, key, err = asyncio.run(gemini_post("models/lyria-3-pro-preview:generateContent", {}))

        self.assertIsNone(data)
        self.assertIsNone(key)
        self.assertIn("API_KEY_INVALID", err or "")
        self.assertEqual(removed, [])


    def test_gemini_post_retries_dns_failure_before_rotating_key(self):
        from aiohttp import ClientConnectorDNSError
        from aiohttp.client_reqrep import ConnectionKey
        from shared_types import gemini_post

        valid = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
        calls = 0

        class FakeResponse:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            async def json(self):
                return valid

        class FakeSession:
            def post(self, *_args, **_kwargs):
                nonlocal calls
                calls += 1
                if calls == 1:
                    key = ConnectionKey("generativelanguage.googleapis.com", 443, True, True, None, None, None, None)
                    raise ClientConnectorDNSError(key, OSError("Temporary failure in name resolution"))
                return FakeResponse()

        with (
            patch("keys.load_keys", new=AsyncMock(return_value=["same-key"])),
            patch("asyncio.sleep", new=AsyncMock()),
            patch("aiohttp.ClientSession", return_value=FakeSession()),
        ):
            data, key, err = asyncio.run(gemini_post("models/test:generateContent", {}))

        self.assertEqual(calls, 2)
        self.assertEqual(key, "same-key")
        self.assertEqual(data, valid)
        self.assertIsNone(err)

    def test_generate_music_cleans_dns_failure_message(self):
        from services.music_service import generate_music

        async def fake_post(*_args, **_kwargs):
            return None, None, "lyria-pro: ClientConnectorDNSError: Cannot connect to host generativelanguage.googleapis.com:443 ssl:default [Temporary failure in name resolution]"

        with (
            patch("services.music_service.load_keys", new=AsyncMock(return_value=["key"])),
            patch("services.music_service.gemini_post", new=fake_post),
        ):
            _, _, error = asyncio.run(generate_music("test", "lyria-pro"))

        self.assertEqual(error, "Lyria: DNS временно не резолвит generativelanguage.googleapis.com. Проверь DNS/сеть контейнера и повтори.")

    def test_music_block_diagnoser_pinpoints_offending_line(self):
        from services.music_service import _diagnose_block
        import asyncio as _asyncio

        blocked = {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}, "candidates": []}
        clean = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

        async def fake_post(path, payload, timeout):
            text = payload["contents"][0]["parts"][0]["text"]
            return (blocked if "Моргенштерна" in text else clean, "key", None)

        with patch("services.music_service.gemini_post", fake_post):
            result = _asyncio.run(_diagnose_block("строка один\nв стиле Моргенштерна\nстрока три"))

        self.assertIn("Строка 2", result)
        self.assertIn("Моргенштерна", result)

    def test_music_block_diagnoser_skips_single_line(self):
        from services.music_service import _diagnose_block
        import asyncio as _asyncio

        with patch("services.music_service.gemini_post", new=AsyncMock()):
            result = _asyncio.run(_diagnose_block("одна строка"))

        self.assertEqual(result, "")

    def test_project_json_rejects_non_object_root(self):
        from services.code_service import _extract_project_json

        for raw in ("[]", "null", '"text"'):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "object"):
                _extract_project_json(raw)

    def test_mvsep_missing_token_fails_before_network(self):
        from services import mvsep_service

        with (
            patch.object(mvsep_service, "MVSEP_API_TOKEN", ""),
            patch.object(mvsep_service.aiohttp, "ClientSession", side_effect=AssertionError("network called")) as session,
        ):
            result, error = asyncio.run(mvsep_service.mvsep_separate(b"audio"))

        self.assertIsNone(result)
        self.assertIn("MVSEP_API_TOKEN", error)
        session.assert_not_called()

    def test_upscaler_rejects_unknown_mode_without_loading_model(self):
        from services.upscale_service import upscale_image

        result, error = asyncio.run(upscale_image(b"image", mode="bogus"))

        self.assertIsNone(result)
        self.assertIn("Неизвестный режим", error)

    def test_project_generation_retries_malformed_model_json(self):
        import services.code_service as code_service

        malformed = {
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"files":[{"path":"app.py","content":"print(1)"}]'}]}}]
        }
        valid = {
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": (
                '{"project_name":"demo","summary":"Готово","run_instructions":"python app.py",'
                '"files":[{"path":"app.py","content":"print(1)"}]}'
            )}]}}]
        }
        post = AsyncMock(side_effect=[(malformed, "key-1", None), (valid, "key-2", None)])

        with (
            patch.object(code_service, "load_keys", new=AsyncMock(return_value=["key"])),
            patch.object(code_service, "gemini_post", post),
        ):
            project = asyncio.run(code_service.generate_project_with_gemini("сделай app"))

        self.assertTrue(project["ok"])
        self.assertEqual(project["project_name"], "demo")
        self.assertEqual(post.await_count, 2)

    def test_project_generation_returns_real_json_error_after_all_models_fail(self):
        import services.code_service as code_service

        malformed = {
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"files":['}]}}]
        }
        post = AsyncMock(return_value=(malformed, "key", None))

        with (
            patch.object(code_service, "load_keys", new=AsyncMock(return_value=["key"])),
            patch.object(code_service, "gemini_post", post),
        ):
            project = asyncio.run(code_service.generate_project_with_gemini("сделай app"))

        self.assertFalse(project["ok"])
        self.assertIn("JSONDecodeError", project["error"])
        self.assertIn("Expecting", project["error"])
        self.assertEqual(post.await_count, 3)

if __name__ == "__main__":
    unittest.main()
