"""Unit tests for upgraded /r34 search, streaming downloads, album chunking & ZIP packaging."""

import asyncio
import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


class R34UpgradeTests(unittest.TestCase):
    def setUp(self):
        import handlers.r34 as r34_h
        r34_h._active_r34_users.clear()
        r34_h._user_r34_cooldowns.clear()

    def test_parse_r34_args_handles_counts_and_zip_flag(self):
        from handlers.r34 import _parse_r34_args

        self.assertEqual(_parse_r34_args('/r34'), ('', 3, False))
        self.assertEqual(_parse_r34_args('/r34 hutao'), ('hutao', 3, False))
        self.assertEqual(_parse_r34_args('/r34 hutao 5'), ('hutao', 5, False))
        self.assertEqual(_parse_r34_args('/r34@MyBot hu tao 250', max_count=99), ('hu tao', 99, False))
        self.assertEqual(_parse_r34_args('/r34 hutao 12 zip', max_count=99), ('hutao', 12, True))
        self.assertEqual(_parse_r34_args('/r34 hutao zip 12', max_count=99), ('hutao', 12, True))
        self.assertEqual(_parse_r34_args('/r34 hutao zip', max_count=99), ('hutao', 3, True))
        self.assertEqual(_parse_r34_args('/r34 2b 7', max_count=99), ('2b', 7, False))
        self.assertEqual(_parse_r34_args('/r34 2b', max_count=99), ('2b', 3, False))

    def test_search_r34_reports_live_progress_and_exceeds_old_24_cap(self):
        import services.r34_service as r34

        events = []

        async def on_progress(info):
            events.append(info)

        yandere_urls = [('Yandere', f'https://files.yande.re/sample/y{i}.jpg') for i in range(20)]
        danbooru_urls = [('Danbooru', f'https://cdn.donmai.us/sample/d{i}.jpg') for i in range(20)]
        fc_fallback = AsyncMock(return_value=[])

        with (
            patch.object(r34, '_resolve_danbooru_tags', new=AsyncMock(return_value=['hu_tao'])),
            patch.object(r34, '_search_moebooru', new=AsyncMock(side_effect=[yandere_urls, []])),
            patch.object(r34, '_search_danbooru', new=AsyncMock(return_value=danbooru_urls)),
            patch.object(r34, '_search_e621', new=AsyncMock(return_value=[])),
            patch.object(r34, '_search_firecrawl_fallback', fc_fallback),
        ):
            results = asyncio.run(r34.search_r34('hutao', count=35, on_progress=on_progress))

        self.assertEqual(len(results), 35)
        fc_fallback.assert_not_awaited()
        self.assertEqual(len(events), 4)
        self.assertEqual(events[-1]['done_sources'], 4)
        self.assertEqual(events[-1]['found'], 40)

    def test_download_image_bytes_skips_oversized_content_length_without_reading(self):
        import services.r34_service as r34

        iter_called = False

        class FakeContent:
            async def iter_chunked(self, _n):
                nonlocal iter_called
                iter_called = True
                yield b'x' * 1024

        class FakeResp:
            status = 200
            headers = {'Content-Type': 'image/jpeg', 'Content-Length': str(50 * 1024 * 1024)}
            content = FakeContent()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class FakeSession:
            def get(self, *args, **kwargs):
                return FakeResp()

        with patch.object(r34, 'is_safe_url', return_value=True):
            out = asyncio.run(r34.download_image_bytes(FakeSession(), 'https://cdn.donmai.us/sample/huge.jpg'))

        self.assertIsNone(out)
        self.assertFalse(iter_called)

    def test_build_zip_parts_splits_by_size_and_deletes_temp_jpegs(self):
        from handlers.r34 import _build_zip_parts

        with tempfile.TemporaryDirectory() as tmpdir:
            downloaded = []
            payload = b'\xff\xd8\xff' + (b'A' * (1_100_000))
            for i in range(1, 6):
                p = os.path.join(tmpdir, f'r34_test_{i:03d}.jpg')
                with open(p, 'wb') as f:
                    f.write(payload)
                downloaded.append(('Danbooru', p, f'r34_test_{i:03d}.jpg', len(payload)))

            # Limit 2.5 MB -> 2 files per zip -> 3 parts (2 + 2 + 1)
            parts = _build_zip_parts(downloaded, tmpdir, 'test', max_zip_bytes=2_500_000)

            self.assertEqual(len(parts), 3)
            self.assertEqual([p[2] for p in parts], [2, 2, 1])
            self.assertEqual(parts[0][1], 'r34_test_part1_of_3.zip')
            self.assertEqual(parts[2][1], 'r34_test_part3_of_3.zip')

            # Original temp JPEGs must be deleted immediately after zipping
            for _, orig_path, _, _ in downloaded:
                self.assertFalse(os.path.exists(orig_path))

            # Verify archives are readable valid ZIP files
            total_archived = 0
            for zip_path, _, expected_cnt, zsize, _ in parts:
                self.assertTrue(os.path.exists(zip_path))
                self.assertGreater(zsize, 0)
                with zipfile.ZipFile(zip_path, 'r') as zf:
                    names = zf.namelist()
                    self.assertEqual(len(names), expected_cnt)
                    total_archived += len(names)
            self.assertEqual(total_archived, 5)

    def test_cmd_r34_chunks_11_photos_into_album_of_10_plus_single_photo(self):
        import handlers.r34 as r34_h

        wait_msg = SimpleNamespace(
            edit_text=AsyncMock(),
            delete=AsyncMock(),
        )
        message = SimpleNamespace(
            chat=SimpleNamespace(id=100, is_forum=False),
            from_user=SimpleNamespace(id=42),
            message_id=7,
            message_thread_id=None,
            caption=None,
            text='/r34 hutao 11',
            reply=AsyncMock(return_value=wait_msg),
            reply_photo=AsyncMock(),
            reply_media_group=AsyncMock(),
            reply_document=AsyncMock(),
            bot=SimpleNamespace(send_photo=AsyncMock()),
        )

        candidates = [('Danbooru', f'https://cdn.donmai.us/sample/img_{i}.jpg') for i in range(15)]

        async def fake_search(tag, limit, on_progress=None):
            if on_progress:
                await on_progress({
                    'stage': 'search',
                    'source': 'Danbooru',
                    'found': len(candidates),
                    'done_sources': 4,
                    'total_sources': 4,
                    'sources': {'Danbooru': len(candidates)},
                })
            return candidates

        async def fake_download_to_file(session, url, dest_path, max_size=10 * 1024 * 1024):
            data = b'\xff\xd8\xff' + b'0' * 5000
            with open(dest_path, 'wb') as f:
                f.write(data)
            return len(data)

        with (
            patch.object(r34_h, 'search_r34', side_effect=fake_search),
            patch.object(r34_h, 'download_image_to_file', side_effect=fake_download_to_file),
            patch.object(r34_h, 'R34_ALBUM_DELAY', 0.0),
            patch.object(r34_h, 'R34_ZIP_THRESHOLD', 20),
        ):
            asyncio.run(r34_h.cmd_r34(message))

        # First 10 sent via reply_media_group, remaining 1 sent via reply_photo (never 1-item media group)
        self.assertEqual(message.reply_media_group.await_count, 1)
        sent_album = message.reply_media_group.await_args.kwargs['media']
        self.assertEqual(len(sent_album), 10)
        self.assertEqual(message.reply_photo.await_count, 1)
        self.assertEqual(message.reply_document.await_count, 0)
        wait_msg.delete.assert_awaited_once()
        # Status updates reported found count, download progress, and album sending
        edited_texts = [call.args[0] for call in wait_msg.edit_text.await_args_list]
        self.assertTrue(any('найдено 15 ссылок' in t.lower() for t in edited_texts))
        self.assertTrue(any('загрузка:' in t.lower() for t in edited_texts))
        self.assertTrue(any('отправляю альбом 1/2' in t.lower() for t in edited_texts))

    def test_cmd_r34_sends_zip_when_above_threshold_or_explicit_zip(self):
        import handlers.r34 as r34_h

        wait_msg = SimpleNamespace(
            edit_text=AsyncMock(),
            delete=AsyncMock(),
        )
        message = SimpleNamespace(
            chat=SimpleNamespace(id=100, is_forum=False),
            from_user=SimpleNamespace(id=99),
            message_id=8,
            message_thread_id=None,
            caption=None,
            text='/r34 hutao 25',
            reply=AsyncMock(return_value=wait_msg),
            reply_photo=AsyncMock(),
            reply_media_group=AsyncMock(),
            reply_document=AsyncMock(),
            bot=SimpleNamespace(send_photo=AsyncMock()),
        )

        candidates = [('Yandere', f'https://files.yande.re/sample/img_{i}.jpg') for i in range(40)]
        downloaded_calls = 0

        async def fake_search(tag, limit, on_progress=None):
            return candidates

        async def fake_download_to_file(session, url, dest_path, max_size=10 * 1024 * 1024):
            nonlocal downloaded_calls
            downloaded_calls += 1
            data = b'\xff\xd8\xff' + b'1' * 6000
            with open(dest_path, 'wb') as f:
                f.write(data)
            return len(data)

        with (
            patch.object(r34_h, 'search_r34', side_effect=fake_search),
            patch.object(r34_h, 'download_image_to_file', side_effect=fake_download_to_file),
            patch.object(r34_h, 'R34_ALBUM_DELAY', 0.0),
            patch.object(r34_h, 'R34_ZIP_THRESHOLD', 20),
            patch.object(r34_h, 'R34_DOWNLOAD_CONCURRENCY', 4),
        ):
            asyncio.run(r34_h.cmd_r34(message))

        # Should send as ZIP document (not albums), and stop downloading well before all 40 candidates
        self.assertEqual(message.reply_document.await_count, 1)
        self.assertEqual(message.reply_media_group.await_count, 0)
        self.assertEqual(message.reply_photo.await_count, 0)
        self.assertLessEqual(downloaded_calls, 29)  # 25 target + at most 4 in-flight workers
        doc_arg = message.reply_document.await_args.kwargs['document']
        self.assertEqual(doc_arg.filename, 'r34_hutao_25.zip')
        wait_msg.delete.assert_awaited_once()
        edited_texts = [call.args[0] for call in wait_msg.edit_text.await_args_list]
        self.assertTrue(any('упаковываю 25 артов' in t.lower() for t in edited_texts))
        self.assertTrue(any('отправляю zip-архив' in t.lower() for t in edited_texts))

    def test_cmd_r34_explicit_zip_and_cooldown_and_active_lock(self):
        import handlers.r34 as r34_h

        wait_msg = SimpleNamespace(edit_text=AsyncMock(), delete=AsyncMock())
        message = SimpleNamespace(
            chat=SimpleNamespace(id=100, is_forum=False),
            from_user=SimpleNamespace(id=777),
            message_id=9,
            message_thread_id=None,
            caption=None,
            text='/r34 hutao 4 zip',
            reply=AsyncMock(return_value=wait_msg),
            reply_photo=AsyncMock(),
            reply_media_group=AsyncMock(),
            reply_document=AsyncMock(),
            bot=SimpleNamespace(send_photo=AsyncMock()),
        )

        candidates = [('Danbooru', f'https://cdn.donmai.us/sample/z_{i}.jpg') for i in range(6)]

        async def fake_search(tag, limit, on_progress=None):
            return candidates

        async def fake_download_to_file(session, url, dest_path, max_size=10 * 1024 * 1024):
            data = b'\xff\xd8\xff' + b'2' * 5000
            with open(dest_path, 'wb') as f:
                f.write(data)
            return len(data)

        with (
            patch.object(r34_h, 'search_r34', side_effect=fake_search),
            patch.object(r34_h, 'download_image_to_file', side_effect=fake_download_to_file),
            patch.object(r34_h, 'R34_COOLDOWN_SECONDS', 15),
        ):
            asyncio.run(r34_h.cmd_r34(message))
            # Explicit zip sends document even for 4 items
            self.assertEqual(message.reply_document.await_count, 1)
            self.assertEqual(message.reply_document.await_args.kwargs['document'].filename, 'r34_hutao_4.zip')

            # Immediate second call triggers cooldown
            message.reply.reset_mock()
            asyncio.run(r34_h.cmd_r34(message))
            self.assertIn('подожди', message.reply.await_args.args[0].lower())

        # Active user lock blocks concurrent runs
        r34_h._user_r34_cooldowns.clear()
        r34_h._active_r34_users.add(777)
        message.reply.reset_mock()
        asyncio.run(r34_h.cmd_r34(message))
        self.assertIn('уже идёт загрузка', message.reply.await_args.args[0].lower())


if __name__ == '__main__':
    unittest.main()
