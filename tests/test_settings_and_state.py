"""Tests for centralized settings.py, TTLDict bounds/eviction, and core utility bugfixes."""

import os
import time
import unittest
from unittest.mock import patch


class SettingsAndStateTests(unittest.TestCase):
    def test_settings_from_env_without_dotenv_uses_clean_defaults(self):
        from settings import Settings

        with patch.dict(os.environ, {}, clear=True):
            cfg = Settings.from_env(dotenv_path=None)

        self.assertEqual(cfg.llm.deepseek_model, "deepseek-v4-flash")
        self.assertEqual(cfg.music.music_cooldown_seconds, 20)
        self.assertEqual(cfg.upscale.tile_size, 512)
        self.assertIn("suno-v6", cfg.music.suno_models)
        self.assertIn("web_search", cfg.agent.tool_budgets)
        self.assertIn("gemini", cfg.media.default_image_models)

    def test_config_facade_matches_settings(self):
        import config
        from settings import settings

        self.assertEqual(config.OMNIROUTE_AGENT_MODEL, settings.llm.omniroute_agent_model)
        self.assertEqual(config.DEEPSEEK_MODEL, settings.llm.deepseek_model)
        self.assertEqual(config.SUNO_POLL_INTERVAL, settings.music.suno_poll_interval)
        self.assertEqual(config.MUSIC_COOLDOWN_SECONDS, settings.music.music_cooldown_seconds)
        self.assertEqual(config.REPLICATE_MENU_LIMIT, settings.media.replicate_menu_limit)
        self.assertEqual(config.SYSTEM_PROMPT, settings.prompts.system_prompt)

    def test_ttl_dict_expires_and_evicts_oldest(self):
        from state import TTLDict

        cache = TTLDict(ttl=0.05, max_size=2)
        cache["a"] = 1
        cache["b"] = 2
        cache["c"] = 3
        self.assertEqual(len(cache), 2)
        self.assertNotIn("a", cache)
        self.assertEqual(cache["c"], 3)

        time.sleep(0.06)
        self.assertNotIn("b", cache)
        self.assertIsNone(cache.get("c"))
        self.assertEqual(cache.prune(), 0)

    def test_is_banned_respects_db_banned_user_ids(self):
        import state
        import utils

        test_uid = 999888777
        state.banned_user_ids.discard(test_uid)
        try:
            self.assertFalse(utils.is_banned(test_uid))
            state.banned_user_ids.add(test_uid)
            self.assertTrue(utils.is_banned(test_uid))
        finally:
            state.banned_user_ids.discard(test_uid)

    def test_validate_generated_files_in_process_syntax_check(self):
        from handlers.common import _validate_generated_files

        ok, errs = _validate_generated_files([
            {"path": "app.py", "content": "x = 1 + 2\n"},
            {"path": "data.json", "content": '{"ok": true}'},
            {"path": "index.html", "content": '<!doctype html><meta charset="utf-8"><p>hi</p>'},
        ])
        self.assertTrue(ok)
        self.assertEqual(errs, [])

        bad_ok, bad_errs = _validate_generated_files([
            {"path": "broken.py", "content": "def f(:\n    pass\n"},
        ])
        self.assertFalse(bad_ok)
        self.assertTrue(any("broken.py" in e for e in bad_errs))


if __name__ == "__main__":
    unittest.main()
