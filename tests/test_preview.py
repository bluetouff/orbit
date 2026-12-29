import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('preview', Path(__file__).parents[1] / 'scripts/preview.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


class PreviewTests(unittest.TestCase):
    def test_asset_checks_include_final_directory_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            web = root / 'web'
            docs = web / 'docs'
            docs.mkdir(parents=True)
            index = docs / 'index.html'
            index.write_bytes(b'page')
            with patch.object(p, 'WEB', web):
                self.assertEqual(p.web_asset('/docs/'), (b'page', 'text/html'))
                other = root / 'other.html'
                index.rename(other)
                index.symlink_to(other)
                self.assertIsNone(p.web_asset('/docs/'))
                self.assertIsNone(p.web_asset('/docs/index.html'))
                (web / 'copy').symlink_to(docs)
                self.assertIsNone(p.web_asset('/copy/'))

    def test_local_logos_remain_offline_on_cache_miss(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = p.PublicCache(logo_dir=root)
            (root / 'present.png').write_bytes(b'local')
            with patch.object(cache, 'fetch') as fetch:
                self.assertEqual(cache.get('/logos/present.png'), (b'local', 'image/png'))
                self.assertIsNone(cache.get('/logos/missing.png')[0])
                fetch.assert_not_called()

    def test_local_snapshot_preserves_timestamps_and_does_not_fetch(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'snapshot.json'
            raw = json.dumps({'snapshot': '2020-01-01T00:00:00Z', 'coins': []}).encode()
            file.write_bytes(raw)
            cache = p.PublicCache(file)
            with patch.object(cache, 'fetch') as fetch:
                self.assertEqual(cache.get('/data.json'), (raw, 'application/json'))
                fetch.assert_not_called()
            file.write_text('invalid')
            self.assertIsNone(cache.get('/data.json')[0])

    def test_local_logo_traversal_and_symlink_escape_never_expose_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            logos = root / 'logos'
            logos.mkdir()
            secret = root / 'private.png'
            secret.write_bytes(b'synthetic-private-test')
            (logos / 'test.png').symlink_to(secret)
            cache = p.PublicCache(logo_dir=logos)
            with patch.object(cache, 'fetch') as fetch:
                for path in ['/logos/../private.png', '/logos/%2e%2e/private.png', '/logos/test.png', '/env.example']:
                    self.assertIsNone(cache.get(path)[0])
                fetch.assert_not_called()
