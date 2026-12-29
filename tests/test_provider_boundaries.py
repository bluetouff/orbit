"""Synthetic boundary fixtures, never application or preview data."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from test_builder import b, v, coin


class ProviderBoundaryTests(unittest.TestCase):
    def test_public_files_are_replaced_without_following_links_or_partial_writes(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(b, 'OUT_DIR', directory):
            root = Path(directory)
            original = root / 'original'
            original.write_text('{"saved":true}')
            dest = root / 'orbit.json'
            dest.symlink_to(original)
            self.assertEqual(b.load_previous(), {})
            b.publish_snapshot({'status': {'coingecko_markets': {}, 'coingecko_global': {}}})
            self.assertFalse(dest.is_symlink())
            self.assertEqual(original.read_text(), '{"saved":true}')
            self.assertEqual(dest.stat().st_mode & 0o777, 0o644)
            before = dest.read_bytes()
            with patch.object(b.os, 'replace', side_effect=OSError), self.assertRaises(OSError):
                b.publish_file(dest, b'new')
            self.assertEqual(dest.read_bytes(), before)
            self.assertEqual(set(root.iterdir()), {original, dest})

    def test_shared_cooldown_file_fails_before_network(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(b, 'OUT_DIR', directory):
            state = Path(b.rate_limit_path())
            state.write_text('{"retry_at":0,"failures":0}')
            (state.parent / 'other').hardlink_to(state)
            with patch.object(b, 'fetch') as request:
                with self.assertRaises(ValueError):
                    b.cg('global', {})
                request.assert_not_called()

    def test_macro_failure_omits_request_details_from_logs_and_status(self):
        from io import StringIO
        marker = 'synthetic-only'
        with patch.object(b, 'FRED_KEY', marker), patch.object(b.sys, 'stderr', new_callable=StringIO) as log, \
                patch.object(b, 'fetch', side_effect=OSError(marker)):
            data, status = b.get_macro()
        self.assertIsNone(data)
        self.assertFalse(status['ok'])
        self.assertNotIn(marker, json.dumps(status) + log.getvalue())

    def test_logo_response_limit_applies_during_read(self):
        with patch.object(b._OPENER, 'open') as request:
            stream = request.return_value.__enter__.return_value
            stream.read.side_effect = lambda size: b'x' * size
            with self.assertRaises(ValueError):
                b.fetch('https://assets.coingecko.com/a.png', binary=True)
            stream.read.assert_called_once_with(min(b.MAX_BYTES, b.LOGO_MAX_BYTES) + 1)

    def test_logo_cache_checks_format_size_and_local_file(self):
        url = 'https://assets.coingecko.com/a.png'
        item = {'id': 'a', 'image': url + '?v=1'}
        image = (Path(__file__).parents[1] / 'web/screens/bubbles-fr.webp').read_bytes()
        with tempfile.TemporaryDirectory() as directory, patch.object(b, 'LOGO_DIR', directory):
            dest = Path(directory) / 'a.png'
            for body in (b'', b'unavailable response', image[:12], image + bytes(b.LOGO_MAX_BYTES)):
                with patch.object(b, 'fetch', return_value=body):
                    self.assertFalse(b.cache_logo(item))
                    self.assertFalse(dest.exists())
            with patch.object(b, 'fetch', return_value=image) as fetch:
                self.assertTrue(b.cache_logo(item))
                fetch.assert_called_once_with(url, binary=True)
            self.assertEqual(dest.read_bytes(), image)
            self.assertTrue(b.has_logo('a'))
            (dest.parent / 'linked.png').symlink_to(dest)
            self.assertFalse(b.has_logo('linked'))

    def test_identifiers_follow_browser_ascii_rules(self):
        for module in (b, v):
            for regex in (module.COIN_ID_RE, module.SYMBOL_RE):
                self.assertIsNotNone(regex.fullmatch('Token-01'))
                self.assertIsNone(regex.fullmatch('to\u212aen'))

    def setUp(self):
        context = patch.object(b, 'TOP', 2)
        context.start()
        self.addCleanup(context.stop)

    def test_tokens_are_rejected_even_when_legacy_metadata_is_incomplete(self):
        variants = [{'asset_type': 'xstock'}, {'price_source': 'kraken'},
                    {'id': 'apple-xstock'}, {'name': 'Apple xStock'}]
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / 'orbit.json'
            for change in variants:
                raw = {**coin(), **change}
                self.assertIsNone(b.normalize_coin(raw, False))
                snapshot.write_text(json.dumps({'snapshot': b.utc_now(), 'count': 1, 'coins': [raw]}))
                self.assertEqual(v.main(str(snapshot)), 1)

    def test_identity_is_not_truncated_and_logo_requests_stay_allowlisted(self):
        for cid in ["../secret", "bad\n", "x" * 81, ["test"], "test/../key"]:
            self.assertIsNone(b.normalize_coin({**coin(), "id": cid}, True))
        urls = ["http://assets.coingecko.com/a.png", "https://assets.coingecko.com.evil.invalid/a.png", "https://user:pass@assets.coingecko.com/a.png", "https://assets.coingecko.com:444/a.png", "https://127.0.0.1/a.png"]
        with tempfile.TemporaryDirectory() as directory, patch.object(b, "LOGO_DIR", directory), patch.object(b, "fetch") as fetch:
            for url in urls:
                self.assertFalse(b.cache_logo({"id": "test-xstock", "image": url}))
            fetch.assert_not_called()

    def test_build_deduplicates_feeds_and_caps_failed_logo_attempts(self):
        markets = [coin("test-xstock"), coin("undiscovered-xstock"), coin("bitcoin"), coin("ethereum")]
        with tempfile.TemporaryDirectory() as directory, patch.object(b, "OUT_DIR", directory), patch.object(b, "LOGO_DIR", directory), patch.object(b, "LOGO_FETCH_PER_RUN", 2), patch.object(b, "load_previous", return_value={}), patch.object(b, "get_markets", return_value=markets), patch.object(b, 'get_context', return_value=({}, {'alternative_me': {'ok': False}, 'coingecko_votes': {'ok': False}})), patch.object(b, "get_macro", return_value=(None, {"ok": False})), patch.object(b, "cg", return_value={}), patch.object(b, "cache_logo", return_value=False) as logos:
            b.build()
            data = json.loads((Path(directory) / "orbit.json").read_text())
        self.assertEqual(logos.call_count, 2)
        self.assertEqual([c["id"] for c in data["coins"]], ["bitcoin", "ethereum"])
        self.assertEqual(data["status"]["coingecko_markets"]["valid"], 2)

    def test_coingecko_keys_use_headers_and_never_query_strings(self):
        for tier in ("demo", "pro"):
            with tempfile.TemporaryDirectory() as directory, patch.object(b, 'OUT_DIR', directory), patch.object(b, "CG_TIER", tier), patch.object(b, "CG_KEY", "synthetic-test-only"), patch.object(b, "fetch", return_value=[]) as request:
                b.cg("coins/markets", {"page": 1})
            self.assertNotIn("synthetic-test-only", request.call_args.args[0])
            self.assertEqual(request.call_args.kwargs["headers"], {f"x-cg-{tier}-api-key": "synthetic-test-only"})

    def test_redirects_cannot_escape_provider_allowlists(self):
        self.assertIsNone(b._NoRedirect().redirect_request(None, None, 302, "redirect", {}, "http://127.0.0.1/private"))
