"""Exercise tracked-source selection and explicit no-Git repack using synthetic files."""
import io
import json
import os
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from source_archive import MANIFEST, source_names, write_source_zip

FIXED = (2020, 1, 1, 0, 0, 0)
PREFIX = 'UltraDeck-Extension-fixture'


class SourceArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.environment = patch.dict(os.environ, {
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_TERMINAL_PROMPT': '0',
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def write(self, root, name, data=b'synthetic bytes'):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def git(self, root, *args):
        return subprocess.run(['git', '-C', str(root), *args], check=True,
                              capture_output=True, timeout=10).stdout

    def manifest(self, root, names):
        return self.write(root, MANIFEST, json.dumps({'schema': 1, 'files': names}).encode())

    def archive(self, root, names):
        out = io.BytesIO()
        write_source_zip(root, out, PREFIX, names, fixed=FIXED)
        return out.getvalue()

    def archive_files(self, data):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {name.removeprefix(PREFIX + '/'): archive.read(name)
                    for name in archive.namelist()}

    def tracked_fixture(self):
        self.git(self.root, 'init', '-q', '--template=')
        self.git(self.root, 'config', 'core.autocrlf', 'false')
        eligible = {'README.md': b'fixture README', 'docs/guide.md': b'fixture docs',
                    'shared-runtime-source/runtime.js': b'fixture runtime',
                    'scripts/build.py': b'fixture build', 'tests/fixture.py': b'fixture tests'}
        excluded = {'src/generated.js': b'excluded tracked generated source',
                    'dist/build.js': b'excluded build', 'releases/old.zip': b'excluded release'}
        for name, data in {**eligible, **excluded}.items():
            self.write(self.root, name, data)
        self.git(self.root, 'add', '--', *eligible, *excluded)
        for name in ('.env', 'docs/local-session.txt', 'package-lock.json', 'artifacts/marker.txt'):
            self.write(self.root, name, b'UNTRACKED SYNTHETIC SENTINEL')
        return eligible

    def test_tracked_archive_and_extracted_repack_preserve_selected_bytes(self):
        eligible = self.tracked_fixture()
        with patch.dict(os.environ, {'GIT_INDEX_FILE': str(self.root / 'missing-index'),
                                     'GIT_DIR': str(self.root / 'missing-git')}):
            names = source_names(self.root)
        self.assertEqual(names, sorted(eligible))
        first = self.archive(self.root, names)
        first_files = self.archive_files(first)
        manifest_bytes = first_files.pop(MANIFEST)
        self.assertEqual(first_files, eligible)
        self.assertEqual(json.loads(manifest_bytes), {'schema': 1, 'files': names})
        with tempfile.TemporaryDirectory() as extracted:
            # The generated archive has already been restricted to the exact
            # safe fixture names above; this is a disposable extraction.
            with zipfile.ZipFile(io.BytesIO(first)) as archive:
                self.assertEqual(set(archive.namelist()),
                                 {PREFIX + '/' + n for n in [*names, MANIFEST]})
                archive.extractall(extracted)
            repack = Path(extracted) / PREFIX
            self.assertFalse((repack / '.git').exists())
            self.write(repack, '.env', b'EXTRACTED LOCAL SYNTHETIC SENTINEL')
            self.write(repack, 'docs/other.txt', b'EXTRACTED LOCAL SYNTHETIC SENTINEL')
            with patch('source_archive.git_version', side_effect=AssertionError('no-Git repack must not invoke Git')):
                self.assertEqual(source_names(repack), names)
                second_files = self.archive_files(self.archive(repack, source_names(repack)))
            self.assertEqual(second_files, {**eligible, MANIFEST: manifest_bytes})

    def test_missing_tracked_file_refuses_without_manifest_fallback(self):
        self.tracked_fixture()
        (self.root / 'README.md').unlink()
        self.manifest(self.root, ['docs/guide.md'])
        with self.assertRaises(FileNotFoundError):
            source_names(self.root)

    def test_missing_manifest_refuses_no_git_recursive_fallback(self):
        self.write(self.root, 'README.md')
        with self.assertRaises(FileNotFoundError):
            source_names(self.root)

    def test_invalid_manifest_paths_and_duplicate_fields_refused(self):
        invalid = [
            ['../outside.txt'], ['/absolute.txt'], ['C:/absolute.txt'],
            ['docs\\\\file.txt'], ['docs//file.txt'], ['docs/./file.txt'],
            ['docs/file.txt/'], ['docs/space.'], ['dist/file.js'], ['SRC/file.js'],
            [MANIFEST], ['README.md', 'README.md'], ['README.md', 'readme.md'],
            ['z.txt', 'a.txt'], ['docs/file\u0000.txt'], [],
            ['CON'], ['docs/NUL.txt'], ['docs/COM¹.log'], ['aux .txt'],
            ['docs/file?.txt'], ['docs/a<b.txt'], ['docs/file|name'], ['quote".txt'],
            ['Docs/a.txt', 'docs/b.txt'], ['a', 'a/b.txt'],
        ]
        for names in invalid:
            with self.subTest(names=names):
                self.manifest(self.root, names)
                with self.assertRaises(ValueError):
                    source_names(self.root)
        for raw in (b'{"schema":1,"schema":1,"files":["README.md"]}',
                    b'{"schema":true,"files":["README.md"]}',
                    b'{"schema":1,"files":["README.md"],"extra":true}'):
            self.write(self.root, MANIFEST, raw)
            with self.assertRaises(ValueError):
                source_names(self.root)

    def test_manifest_missing_and_nonregular_sources_refuse(self):
        self.manifest(self.root, ['missing.txt'])
        with self.assertRaises(FileNotFoundError):
            source_names(self.root)
        (self.root / 'directory').mkdir()
        self.manifest(self.root, ['directory'])
        with self.assertRaisesRegex(ValueError, 'regular files'):
            source_names(self.root)

    @unittest.skipUnless(os.name == 'posix', 'symlink creation permissions vary')
    def test_manifest_and_tracked_symlinks_are_refused(self):
        target = self.write(self.root, 'target.txt')
        link = self.root / 'link.txt'
        link.symlink_to(target)
        self.manifest(self.root, ['link.txt'])
        with self.assertRaisesRegex(ValueError, 'links'):
            source_names(self.root)
        directory = self.root / 'real'
        self.write(directory, 'file.txt')
        (self.root / 'linked-dir').symlink_to(directory, target_is_directory=True)
        self.manifest(self.root, ['linked-dir/file.txt'])
        with self.assertRaisesRegex(ValueError, 'links'):
            source_names(self.root)
        self.git(self.root, 'init', '-q', '--template=')
        self.git(self.root, 'add', '--', 'link.txt')
        with self.assertRaisesRegex(ValueError, 'regular tracked files'):
            source_names(self.root)


    def test_tracked_index_monitor_is_never_executed_or_reconfigured(self):
        eligible = self.tracked_fixture()
        script = self.write(self.root, 'synthetic-monitor.py',
                            b"from pathlib import Path\nPath(__file__).with_suffix('.called').write_text('called')\nraise SystemExit(1)\n")
        marker = script.with_suffix('.called')
        command = shlex.quote(Path(sys.executable).as_posix()) + ' ' + shlex.quote(script.as_posix())
        self.git(self.root, 'config', 'core.fsmonitor', command)
        self.git(self.root, 'update-index', '--fsmonitor')
        marker.unlink(missing_ok=True)
        # Control exact cached-list invocation on our harmless disposable hook.
        self.git(self.root, 'ls-files', '--cached', '--stage', '-z')
        self.assertTrue(marker.is_file(), 'synthetic index monitor control did not execute')
        marker.unlink()
        self.assertEqual(source_names(self.root), sorted(eligible))
        self.assertFalse(marker.exists(), 'archive selection executed a monitor')
        self.assertEqual(self.git(self.root, 'config', '--get', 'core.fsmonitor').decode().strip(),
                         command)

    def test_legacy_or_unknown_git_refuses_before_checkout_commands(self):
        self.tracked_fixture()
        for version in ('git version 2.35.1', 'git version 2.26.0',
                        'git version 2.35.2-rc0', 'unknown version'):
            with (self.subTest(version=version), patch('source_archive.git_version', return_value=version),
                  patch('source_archive._git') as checkout):
                with self.assertRaisesRegex(ValueError, 'Git 2.35.2 or newer'):
                    source_names(self.root)
                checkout.assert_not_called()


if __name__ == '__main__':
    unittest.main()
