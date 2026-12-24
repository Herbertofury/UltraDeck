"""Explicit regular-source archive selection; never discover local files recursively."""
from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import zipfile

EXCLUDED = {'.git', 'bootstrap', 'bootstrap-v83', 'bootstrap-v84', 'bootstrap-v85',
            'releases', 'dist', 'dist-manual', 'src', 'node_modules', '.wxt',
            '__pycache__', '.pytest_cache'}
MANIFEST = '.ultradeck-source-manifest.json'
MANIFEST_LIMIT = 8 * 1024 * 1024
WINDOWS_RESERVED_NAMES = frozenset({'con', 'prn', 'aux', 'nul', 'conin$', 'conout$'}
                                   | {prefix + digit for prefix in ('com', 'lpt') for digit in '123456789¹²³'})


def relative_name(name):
    if (type(name) is not str or not name or '\\' in name or ':' in name
            or any(ord(char) < 32 or ord(char) == 127 for char in name)):
        raise ValueError('invalid source archive path')
    parts = name.split('/')
    if (any(part in ('', '.', '..') or part.endswith(('.', ' ')) for part in parts)
            or PurePosixPath(name).as_posix() != name):
        raise ValueError('invalid source archive path')
    for part in parts:
        stem = part.split('.', 1)[0].rstrip(' ').casefold()
        if stem in WINDOWS_RESERVED_NAMES or any(char in '<>:"|?*' for char in part):
            raise ValueError('nonportable source archive path')
    return parts


def excluded(parts):
    return any(part.casefold() in EXCLUDED for part in parts)


def canonical_names(names):
    if (not isinstance(names, list) or not names
            or any(type(name) is not str for name in names)):
        raise ValueError('invalid source archive file list')
    if names != sorted(names) or len({name.casefold() for name in names}) != len(names):
        raise ValueError('source archive paths must be sorted and unique')
    prefixes = {}
    for name in names:
        parts = relative_name(name)
        if excluded(parts) or name.casefold() == MANIFEST.casefold():
            raise ValueError('excluded source archive path')
        for index in range(1, len(parts) + 1):
            prefix = tuple(parts[:index])
            key = tuple(part.casefold() for part in prefix)
            identity = (prefix, index == len(parts))
            if key in prefixes and prefixes[key] != identity:
                raise ValueError('case-aliased or conflicting source archive path prefix')
            prefixes[key] = identity
    return names


def regular_path(root, name):
    path = root
    parts = relative_name(name)
    for index, part in enumerate(parts):
        path = path / part
        info = path.lstat()
        if getattr(info, 'st_file_attributes', 0) & 0x400 or stat.S_ISLNK(info.st_mode):
            raise ValueError('source archive links are not supported')
        if index == len(parts) - 1:
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('source archive requires regular files')
        elif not stat.S_ISDIR(info.st_mode):
            raise ValueError('source archive parent must be a regular directory')
    return path, info


def read_regular(root, name, *, limit=None):
    path, before = regular_path(root, name)
    fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns')
    def same(a, b, keys=fields):
        return all(getattr(a, key) == getattr(b, key) for key in keys)
    if limit is not None and before.st_size > limit:
        raise ValueError('source archive manifest exceeds byte limit')
    def safe_open(selected, flags):
        return os.open(selected, flags | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    with open(path, 'rb', opener=safe_open) as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or not same(before, opened):
            raise ValueError('source archive input changed before reading')
        data = stream.read(opened.st_size + 1 if limit is None else limit + 1)
        if limit is not None and len(data) > limit:
            raise ValueError('source archive manifest exceeds byte limit')
        observed = os.fstat(stream.fileno())
        if len(data) != opened.st_size or not same(opened, observed, (*fields, 'st_ctime_ns')):
            raise ValueError('source archive input changed during reading')
    _, after = regular_path(root, name)
    if not same(before, after, (*fields, 'st_ctime_ns')):
        raise ValueError('source archive input changed during reading')
    return before.st_mode, data


def git_environment():
    # Ignore ambient Git repository/index overrides; the explicit project root
    # and its own index determine selection. These read-only commands do not
    # run status, refresh the index, fetch, or inspect untracked files.
    local = {'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE',
             'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES',
             'GIT_CONFIG_COUNT', 'GIT_CONFIG_PARAMETERS'}
    env = {key: value for key, value in os.environ.items()
           if key not in local and not key.startswith(('GIT_CONFIG_KEY_', 'GIT_CONFIG_VALUE_'))}
    env['GIT_TERMINAL_PROMPT'] = '0'
    return env


def git_version():
    return subprocess.run(['git', '--version'], check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                          timeout=30, env=git_environment()).stdout.decode('utf-8').strip()


def require_safe_git():
    # Git <=2.35.1 treated even "false" as a monitor hook pathname.
    # https://git-scm.com/docs/git-config#Documentation/git-config.txt-corefsmonitor
    parsed = re.fullmatch(r'git version (\d+)\.(\d+)\.(\d+)([.\s-].*)?', git_version())
    if not parsed:
        raise ValueError('source archive requires Git 2.35.2 or newer')
    version = tuple(int(parsed.group(i)) for i in range(1, 4))
    if (version < (2, 35, 2)
            or (version == (2, 35, 2) and re.search(r'[.-]rc\d', parsed.group(4) or '', re.I))):
        raise ValueError('source archive requires Git 2.35.2 or newer')


def _git(root, *args):
    # Index loading can refresh a stored fsmonitor extension even for
    # ls-files. Disable it before any local checkout command.
    return subprocess.run(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false',
                           '-c', 'core.untrackedCache=false', '-C', str(root), *args],
                          check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          stdin=subprocess.DEVNULL, timeout=30, env=git_environment()).stdout


def git_names(root):
    require_safe_git()
    actual = Path(_git(root, 'rev-parse', '--show-toplevel').decode('utf-8').strip()).resolve()
    if actual != root.resolve():
        raise ValueError('source archive requires the exact checkout root')
    raw = _git(root, 'ls-files', '--cached', '--stage', '-z')
    if not raw.endswith(b'\0'):
        raise ValueError('invalid or empty source archive index')
    names = []
    for record in raw[:-1].split(b'\0'):
        header, name_bytes = record.split(b'\t', 1)
        mode, oid, stage = header.split(b' ')
        name = name_bytes.decode('utf-8')
        parts = relative_name(name)
        if excluded(parts):
            continue
        if mode not in (b'100644', b'100755') or stage != b'0':
            raise ValueError('source archive requires resolved regular tracked files')
        names.append(name)
    return canonical_names(sorted(names))


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate source archive manifest field')
        result[key] = value
    return result


def manifest_names(root):
    _, raw = read_regular(root, MANIFEST, limit=MANIFEST_LIMIT)
    value = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    if (not isinstance(value, dict) or set(value) != {'schema', 'files'}
            or type(value['schema']) is not int or value['schema'] != 1):
        raise ValueError('invalid source archive manifest')
    return canonical_names(value['files'])


def source_names(root):
    root = Path(root)
    # A failed checkout is not a fallback to a possibly stale local manifest.
    # A source-only archive, with no .git entry, uses its generated explicit list.
    try:
        (root / '.git').lstat()
    except FileNotFoundError:
        names = manifest_names(root)
    else:
        names = git_names(root)
    validate_source_paths(root, names)
    manifest_payload(names)
    return names


def validate_source_paths(root, names):
    for name in canonical_names(names):
        regular_path(Path(root), name)


def manifest_payload(names):
    payload = (json.dumps({'schema': 1, 'files': canonical_names(names)}, ensure_ascii=True,
                          separators=(',', ':')) + '\n').encode('utf-8')
    if len(payload) > MANIFEST_LIMIT:
        raise ValueError('source archive manifest exceeds byte limit')
    return payload


def write_source_zip(root, out, prefix, names, *, fixed):
    """Write selected regular bytes and a bounded repack list; no authenticity claim."""
    root = Path(root)
    validate_source_paths(root, names)
    payload = manifest_payload(names)
    def add(z, name, mode, data):
        info = zipfile.ZipInfo(f'{prefix}/{name}', date_time=fixed)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = (mode & 0xffff) << 16
        z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(out, 'w') as z:
        for name in sorted([*names, MANIFEST]):
            if name == MANIFEST:
                add(z, name, 0o100644, payload)
            else:
                mode, data = read_regular(root, name)
                add(z, name, mode, data)
