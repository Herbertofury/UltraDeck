"""Exercise missing release inputs with a disposable synthetic package root."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/package_release.py'
VERSION = '0.0.0-test'


class ReleasePreflightTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.script = self.root / 'scripts/package_release.py'
        self.script.parent.mkdir()
        shutil.copy2(SCRIPT, self.script)
        shutil.copy2(SCRIPT.with_name('source_archive.py'), self.script.with_name('source_archive.py'))
        (self.root / 'package.json').write_text(json.dumps({'version': VERSION}), encoding='utf-8')
        self.docs = self.root / 'docs'
        self.docs.mkdir()
        self.marker = self.root / 'build-called'
        # This substitute never runs a portable build. It only proves whether
        # preflight reached the build call.
        (self.script.parent / 'build_portable.py').write_text(
            'from pathlib import Path\n'
            "Path(__file__).resolve().parents[1].joinpath('build-called').write_text('fixture')\n",
            encoding='utf-8')
        (self.root / '.ultradeck-source-manifest.json').write_text(json.dumps({'schema': 1, 'files': [
            'package.json', 'scripts/build_portable.py', 'scripts/package_release.py', 'scripts/source_archive.py',
        ]}), encoding='utf-8')
        self.out = self.root / 'releases' / f'v{VERSION}'
        self.out.mkdir(parents=True)
        self.old_package = self.out / 'previous-package'
        self.old_package.write_bytes(b'last known good synthetic bytes')

    def evidence(self):
        for extension in ('md', 'json'):
            (self.docs / f'VERIFICATION-v{VERSION}.{extension}').write_text(
                'synthetic test fixture, not verification evidence', encoding='utf-8')

    def run_refusal(self, required):
        result = subprocess.run([sys.executable, str(self.script)], capture_output=True,
                                text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(required, result.stderr)
        self.assertEqual(self.old_package.read_bytes(), b'last known good synthetic bytes')
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ['previous-package'])

    def test_missing_reviewed_markdown_does_not_build_or_delete(self):
        self.evidence()
        (self.docs / f'VERIFICATION-v{VERSION}.md').unlink()
        self.run_refusal(f'VERIFICATION-v{VERSION}.md')
        self.assertFalse(self.marker.exists())

    def test_missing_reviewed_json_does_not_build_or_delete(self):
        self.evidence()
        (self.docs / f'VERIFICATION-v{VERSION}.json').unlink()
        self.run_refusal(f'VERIFICATION-v{VERSION}.json')
        self.assertFalse(self.marker.exists())

    def test_missing_generated_userscript_does_not_delete_previous_package(self):
        self.evidence()
        self.run_refusal(f'Tumblr-UltraWide-Deck-v{VERSION}.user.js')
        self.assertTrue(self.marker.is_file())

    def test_missing_manual_manifest_does_not_delete_previous_package(self):
        self.evidence()
        dist = self.root / 'dist'
        dist.mkdir()
        for site in ('Tumblr','Patreon','X','TikTok'):
            (dist / f'{site}-UltraWide-Deck-v{VERSION}.user.js').write_text(
                'synthetic user script', encoding='utf-8')
        chromium = self.root / 'dist-manual/chromium-mv3'
        chromium.mkdir(parents=True)
        (chromium / 'manifest.json').write_text('{}', encoding='utf-8')
        self.run_refusal('firefox-mv3')
        self.assertTrue(self.marker.is_file())


if __name__ == '__main__':
    unittest.main()
