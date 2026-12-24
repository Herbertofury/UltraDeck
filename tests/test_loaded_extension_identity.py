"""Offline unit checks of CDP evidence selection; not a browser integration test."""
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
        with observe_loaded_extension(self.ctx, object(), self.root) as identity:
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
        with self.assertRaises(RuntimeError), observe_loaded_extension(self.ctx, object(), self.root) as identity:
            for extension_id in (IDENTITY, OTHER):
                for name in PAYLOAD:
                    self.session.emit(extension_id, name)
            identity()
        self.assertTrue(self.session.detached)


if __name__ == "__main__":
    unittest.main()
