"""Identify the unpacked Chromium extension that actually executed in a fixture."""
from contextlib import contextmanager
import re

SCRIPTS = ("site-tiktok.js", "runtime-main.js")
URL = re.compile(r"chrome-extension://([a-p]{32})/(site-tiktok\.js|runtime-main\.js)")


@contextmanager
def observe_loaded_extension(context, page, extension_dir):
    expected = {name: (extension_dir / name).read_bytes().decode("utf-8") for name in SCRIPTS}
    session = context.new_cdp_session(page)
    scripts = []

    def parsed(event):
        match = URL.fullmatch(event.get("url", ""))
        if match and not event.get("hasSourceURL"):
            scripts.append((match.group(1), match.group(2), event["scriptId"]))

    def identity():
        by_id = {}
        # A matching URL alone is insufficient: check the exact built script
        # text from the browser's live execution evidence.
        for extension_id, filename, script_id in scripts:
            source = session.send("Debugger.getScriptSource", {"scriptId": script_id}).get("scriptSource")
            if source == expected[filename]:
                by_id.setdefault(extension_id, set()).add(filename)
        matches = [extension_id for extension_id, files in by_id.items() if files == set(SCRIPTS)]
        if len(matches) != 1:
            raise RuntimeError("Expected one loaded UltraDeck identity with both exact built scripts")
        return matches[0]

    try:
        session.on("Debugger.scriptParsed", parsed)
        session.send("Debugger.enable")
        yield identity
    finally:
        session.detach()
