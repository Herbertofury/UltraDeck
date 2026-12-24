"""Offline unit checks of CDP evidence selection; not a browser integration test."""
from contextlib import redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from loaded_extension_identity import observe_loaded_extension

IDENTITY = "a" * 32
OTHER = "b" * 32
PAYLOAD = {"site-tiktok.js": "/* fixture adapter */", "runtime-main.js": "/* fixture runtime */"}


class FakeSession:
    def __init__(self):
        self.callback = None
        self.sources = {}
        self.enabled = False
        self.detached = False

    def on(self, event, callback):
        assert event == "Debugger.scriptParsed"
        self.callback = callback

    def send(self, command, params=None):
        if command == "Debugger.enable":
            self.enabled = True
        elif command == "Debugger.getScriptSource":
            return {"scriptSource": self.sources[params["scriptId"]]}
        else:
            raise AssertionError(command)

    def emit(self, extension_id, filename, source=None, *, source_url=False):
        assert self.enabled
        script_id = str(len(self.sources) + 1)
        self.sources[script_id] = PAYLOAD[filename] if source is None else source
        self.callback({"url": f"chrome-extension://{extension_id}/{filename}",
                       "scriptId": script_id, "hasSourceURL": source_url})

    def detach(self):
        self.detached = True


class FakeContext:
    def __init__(self):
        self.session = FakeSession()

    def new_cdp_session(self, page):
        return self.session


class LoadedIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name, text in PAYLOAD.items():
            (self.root / name).write_bytes(text.encode("utf-8"))
        self.ctx = FakeContext()
        self.session = self.ctx.session

    def test_exact_live_identity_without_profile_preferences(self):
        with observe_loaded_extension(self.ctx, object(), self.root) as identity:
            self.assertFalse((self.root / "Default" / "Preferences").exists())
            self.session.emit(IDENTITY, "site-tiktok.js")
            self.session.emit(IDENTITY, "runtime-main.js")
            self.session.emit(OTHER, "site-tiktok.js")
            self.assertEqual(identity(), IDENTITY)
        self.assertTrue(self.session.detached)

    def test_missing_mixed_or_nonmatching_scripts_refuse(self):
        with redirect_stderr(io.StringIO()), observe_loaded_extension(self.ctx, object(), self.root) as identity:
            self.session.emit(IDENTITY, "site-tiktok.js")
            self.session.emit(OTHER, "runtime-main.js")
            with self.assertRaises(RuntimeError):
                identity()
            self.session.emit(IDENTITY, "runtime-main.js", source="other source")
            with self.assertRaises(RuntimeError):
                identity()
            self.session.emit(IDENTITY, "runtime-main.js", source_url=True)
            with self.assertRaises(RuntimeError):
                identity()
        self.assertTrue(self.session.detached)

    def test_ambiguous_exact_script_pairs_refuse(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(RuntimeError), observe_loaded_extension(self.ctx, object(), self.root) as identity:
            for extension_id in (IDENTITY, OTHER):
                for name in PAYLOAD:
                    self.session.emit(extension_id, name)
            identity()
        self.assertTrue(self.session.detached)



    def test_failure_diagnostic_is_bounded_and_reports_only_counts_and_hashes(self):
        stderr = io.StringIO()
        different = "synthetic different script body"
        with redirect_stderr(stderr), observe_loaded_extension(self.ctx, object(), self.root) as identity:
            self.session.callback({"url": "https://fixture.invalid/private-marker", "scriptId": "ignored"})
            self.session.emit(IDENTITY, "site-tiktok.js")
            self.session.emit(IDENTITY, "runtime-main.js", source=different)
            self.session.emit(IDENTITY, "runtime-main.js", source_url=True)
            for _ in range(20):
                self.session.emit(OTHER, "runtime-main.js", source=different)
            with self.assertRaises(RuntimeError):
                identity()
        raw = stderr.getvalue()
        data = json.loads(raw.removeprefix("UltraDeck identity diagnostic: "))
        self.assertEqual(data["script_events"], 24)
        self.assertEqual(data["extension_scheme_events"], 23)
        self.assertEqual(data["known_path_events"], 23)
        self.assertEqual(data["source_url_rejected"], 1)
        self.assertEqual(data["matching_text"], 1)
        self.assertEqual(data["mismatching_text"], 21)
        self.assertEqual(data["source_reads"], 22)
        self.assertEqual(data["matching_identity_count"], 0)
        self.assertEqual(len(data["observations"]), 16)
        self.assertEqual(data["observations_omitted"], 6)
        self.assertEqual(data["expected_sha256"]["site-tiktok.js"],
                         hashlib.sha256(PAYLOAD["site-tiktok.js"].encode()).hexdigest())
        self.assertEqual(data["observations"][1]["sha256"], hashlib.sha256(different.encode()).hexdigest())
        for value in (different, IDENTITY, OTHER, "fixture.invalid", "private-marker", "chrome-extension://"):
            self.assertNotIn(value, raw)

if __name__ == "__main__":
    unittest.main()
