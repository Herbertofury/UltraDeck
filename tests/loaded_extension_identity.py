"""Identify the unpacked Chromium extension that actually executed in a fixture."""
from contextlib import contextmanager
import hashlib
import json
import re
import sys

SCRIPTS = ("site-tiktok.js", "runtime-main.js")
URL = re.compile(r"chrome-extension://([a-p]{32})/(site-tiktok\.js|runtime-main\.js)")
DIAGNOSTIC_LIMIT = 16


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


@contextmanager
def observe_loaded_extension(context, page, extension_dir):
    expected = {name: (extension_dir / name).read_bytes().decode("utf-8") for name in SCRIPTS}
    session = context.new_cdp_session(page)
    scripts = []
    counts = {"script_events": 0, "extension_scheme_events": 0, "known_path_events": 0,
              "source_url_rejected": 0}

    def parsed(event):
        counts["script_events"] += 1
        url = event.get("url", "")
        if url.startswith("chrome-extension://"):
            counts["extension_scheme_events"] += 1
        match = URL.fullmatch(url)
        if match:
            counts["known_path_events"] += 1
            if event.get("hasSourceURL"):
                counts["source_url_rejected"] += 1
            else:
                scripts.append((match.group(1), match.group(2), event["scriptId"]))

    def identity():
        by_id = {}
        observed = []
        reads = {"source_reads": 0, "missing_text": 0, "matching_text": 0, "mismatching_text": 0}

        def diagnostic(read_failed=False):
            # Only allowlisted fixture filenames, counts and hashes. No script
            # text, URLs, extension IDs, profile/settings, or exception details.
            complete = sum(files == set(SCRIPTS) for files in by_id.values())
            print("UltraDeck identity diagnostic: " + json.dumps({
                **counts, **reads, "source_read_failed": read_failed,
                "matching_identity_count": complete,
                "expected_sha256": {name: text_hash(text) for name, text in expected.items()},
                "observations": observed,
                "observations_omitted": max(0, reads["source_reads"] - len(observed)),
            }, sort_keys=True), file=sys.stderr)

        # A matching URL alone is insufficient: check the exact built script
        # text from the browser's live execution evidence.
        try:
            for extension_id, filename, script_id in scripts:
                source = session.send("Debugger.getScriptSource", {"scriptId": script_id}).get("scriptSource")
                reads["source_reads"] += 1
                if not isinstance(source, str):
                    reads["missing_text"] += 1
                elif source == expected[filename]:
                    reads["matching_text"] += 1
                else:
                    reads["mismatching_text"] += 1
                if len(observed) < DIAGNOSTIC_LIMIT:
                    observed.append({"filename": filename,
                                     "sha256": text_hash(source) if isinstance(source, str) else None})
                if source == expected[filename]:
                    by_id.setdefault(extension_id, set()).add(filename)
        except Exception:
            diagnostic(read_failed=True)
            raise
        matches = [extension_id for extension_id, files in by_id.items() if files == set(SCRIPTS)]
        if len(matches) != 1:
            diagnostic()
            raise RuntimeError("Expected one loaded UltraDeck identity with both exact built scripts")
        return matches[0]

    try:
        session.on("Debugger.scriptParsed", parsed)
        session.send("Debugger.enable")
        yield identity
    finally:
        session.detach()
