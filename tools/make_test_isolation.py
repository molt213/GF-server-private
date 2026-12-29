"""Make a disposable worktree without Git metadata or links; never run tests here."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import ntpath
import re
import stat
import subprocess
import sys

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_isolation import IsolationError, MARKER, copy_location, copy_origin, linked, plain_path, read_copy_marker
from test_copy_fs import pinned, remove_pinned_tree, timestamp_open_file
from test_copy_inputs import (CDN_INPUTS, GATE_INPUTS, FETCH_COPY, FETCH_SOURCE,
                              PATCH_ACTIVE_LUA_COPY, PATCH_ACTIVE_LUA_SOURCE, PEER_LUA_COPY, PEER_LUA_SOURCE)
from test_copy_inventory import tool_exclusion

MAX_BYTES = 64 * 1024 * 1024

# Each ignored input is deliberately selected, not recovered by disabling Git ignores.
TREES = {
    'server/content': 'state, historic gate, regression, Plan2, gasha; L1, mail and shop inputs',
    'server/data': 'handlers, chess and event control; STC and state (no cdn or logs descent)',
    'android-server/app/src/main/python': 'regression/Plan2 source contracts: launcher and Android Python',
    'android-server/app/src/main/java': 'Plan2 source contracts: Android Java',
    'android-server/tools': 'source inspection of Android test tooling (no generated build inputs)',
}
TOP_ONLY = {'server/data/cdn': 'Plan2, daily and resource manifest: STC zip, version and ResConfigLocal'}
EXTRA_FILES = {
    'tools/_lua_new/passbuypassbox.lua': 'PassBuy Lua harness and regression',
    'tools/_lua_new/commonaudio_pcall.lua': 'audio Lua harness, regression and resource manifest',
    'tools/_cdn_lua/CommonCombatSettlementController.lua.lua': 'combat Lua harness',
    'tools/_isolua/runner.lua': 'Pandoc Lua sandbox',
    PEER_LUA_SOURCE: 'test_peer_lua.py; copy as inert source, execute only under a copy-local workspace',
    FETCH_SOURCE: 'regression_check.t_resource_manual_marker; load the exact host implementation as a module, never its CLI',
    PATCH_ACTIVE_LUA_SOURCE: 'verify_test_isolation d; inert source for publication call-chain review only',
    'tools/audio_seed_rows.json': 'audio Lua harness and resource manifest',
    'tools/meta_mem2.bin': 'optional regression symbol table (same size cap)',
    'docs/patches/pass_buy_3010.lua': 'Lua callback fixture (3010 PassBuy)',
    'docs/patches/connection_3060.lua': 'Lua callback fixture',
    'server/samples/samples.json': 'offline gasha/rescue/sixfix reference responses',
}
KEY_FILES = ('server/content/player/l1.json', 'server/content/player/l1.json.tmp',
             'server/content/player/l1.changes.log', 'server/content/player/mail.json',
             'server/data/battle_state.json', 'server/data/events_state.json',
             'server/data/friend_state.json', 'server/data/quest_claim_ledger.json')


def json_line(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'))


def excluded(rel):
    parts = tuple(p.casefold() for p in rel.parts)
    if any(p in {'.git', '.tmp', '.zcode', '.mimosa', '__pycache__', MARKER} for p in parts):
        return True
    if parts[0] == 'logs' or parts[:2] == ('server', 'logs') or parts[:3] == ('server', 'data', 'logs'):
        return True
    if parts == ('server', 'content', 'player', 'l1.json.pre4507grant.bak'):
        return True  # S7 requires an independently authorized fixture, never this old player backup.
    if parts[:3] == ('server', 'data', 'cdn') and len(parts) > 4:
        return True
    return parts[0] == 'android-server' and (
        parts[1:5] == ('app', 'src', 'main', 'assets')
        or any(p in {'build', '.gradle', '.idea', '.cxx', '.kotlin', 'local.properties'} for p in parts[1:]))


def pin_source_directories(path, stack):
    # Pin from the volume root down; do not open a child through a directory
    # that was replaced after an earlier lstat.
    for directory in (*reversed(path.parents), path):
        stack.enter_context(pinned(directory))


def names_in(root, rel):
    with ExitStack() as stack:
        pin_source_directories(root / rel, stack)
        with os.scandir(root / rel) as entries:
            return sorted(rel / entry.name for entry in entries)


def source_info(root, rel, skipped):
    """Diagnose unsafe ancestors before ever opening or traversing their children."""
    for p in (*reversed(rel.parents), rel):
        if p == Path('.'):
            continue
        try:
            info = (root / p).lstat()
        except (FileNotFoundError, NotADirectoryError):
            skipped[p.as_posix()] = 'missing'
            return None
        if linked(info):
            skipped[p.as_posix()] = 'link/reparse/hard link'
            return None
    return info


def walk(root, rel, skipped, *, descend=lambda p: True):
    info = source_info(root, rel, skipped)
    if info is None:
        return
    yield rel, info
    if stat.S_ISDIR(info.st_mode) and descend(rel):
        for child in names_in(root, rel):
            yield from walk(root, child, skipped, descend=descend)


def manifest(root, skipped):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
    env['GIT_OPTIONAL_LOCKS'] = '0'
    listing = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z', '-c', '-o', '--exclude-standard'],
                                      cwd=root, env=env, shell=False)
    selected = set()
    for item in listing.split(b'\0'):
        if not item:
            continue
        rel = Path(os.fsdecode(item))
        if rel.anchor or '..' in rel.parts:
            raise IsolationError('unexpected Git path')
        # Ignore the CDN descendants before lstat, including tracked entries.
        if not excluded(rel):
            reason = tool_exclusion(rel)
            if not reason:
                selected.add(rel)
    # Create the explicit directory roots even when they contain no files.
    required_dirs = set()
    for text in TREES:
        rel = Path(text)
        for path, info in walk(root, rel, skipped, descend=lambda p: not excluded(p) and p.as_posix() != 'server/data/cdn'):
            if not excluded(path):
                (required_dirs if stat.S_ISDIR(info.st_mode) else selected).add(path)
    for text in TOP_ONLY:
        rel = Path(text)
        for path, info in walk(root, rel, skipped, descend=lambda p: p == rel):
            if stat.S_ISDIR(info.st_mode):
                if path == rel:
                    required_dirs.add(path)
            elif not excluded(path):
                selected.add(path)
    return selected | {Path(p) for p in EXTRA_FILES}, required_dirs


def destination(root, raw):
    boundary = root / '.tmp' / 'isolated'
    dest = Path(raw)
    if '..' in dest.parts or (dest.anchor and not dest.is_absolute()):
        raise IsolationError('destination cannot contain traversal or a drive-relative path')
    dest = root / dest
    if dest.parent != boundary or copy_location(dest) != root:
        raise IsolationError('destination must be a single named child of .tmp/isolated')
    for part in dest.relative_to(root).parts:
        reserved = getattr(ntpath, 'isreserved', None)
        device = re.fullmatch(r'(?i:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])', part.split('.')[0].rstrip())
        if (part.rstrip(' .') != part or ':' in part or '~' in part or device
                or (reserved is not None and reserved(part)) or re.search(r'[<>"|?*\x00-\x1f]', part)):
            raise IsolationError('unsafe destination component')
    # Do not mkdir (even parents) until all existing components have passed lstat.
    for p in (*reversed(dest.parents), dest):
        try:
            info = p.lstat()
        except FileNotFoundError:
            break
        if linked(info) or not stat.S_ISDIR(info.st_mode):
            raise IsolationError(f'unsafe destination directory: {p}')
    return dest


def raise_error(exc):
    raise exc


def verify_delete_tree(path):
    plain_path(path)
    for base, dirs, files in os.walk(path, followlinks=False, onerror=raise_error):
        for name in dirs + files:
            item = Path(base) / name
            info = item.lstat()
            if linked(info) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise IsolationError(f'unsafe entry in old copy: {item}')


def ensure_pinned(path, stack, active):
    if path not in active:
        ensure_pinned(path.parent, stack, active)
        path.mkdir(exist_ok=True)
        stack.enter_context(pinned(path))
        active.add(path)


def check_open_source(src, expected):
    opened = os.fstat(src.fileno())
    if (linked(opened) or not stat.S_ISREG(opened.st_mode) or not os.path.samestat(expected, opened)
            or opened.st_size != expected.st_size or opened.st_mtime_ns != expected.st_mtime_ns):
        raise IsolationError('source identity or metadata changed')
    return opened


def copy_regular(source, target, info, *, verify):
    # The caller holds all destination ancestors until after the marker is written.
    # Source bytes are compared with the open file identity before any write.
    digest = hashlib.sha256() if verify else None
    with source.open('rb') as src:
        opened = check_open_source(src, info)
        with target.open('xb') as dst:
            remaining = opened.st_size
            while remaining:
                block = src.read(min(remaining, 1024 * 1024))
                if not block:
                    raise IsolationError('source shortened during copy')
                dst.write(block)
                if digest is not None:
                    digest.update(block)
                remaining -= len(block)
            if src.read(1) or opened.st_mtime_ns != os.fstat(src.fileno()).st_mtime_ns:
                raise IsolationError('source changed during copy')
            dst.flush()
            timestamp_open_file(dst, info)
    with pinned(target, directory=False):
        copy = target.lstat()
        if not stat.S_ISREG(copy.st_mode) or copy.st_size != info.st_size:
            raise IsolationError('destination changed during copy')
        if digest is not None:
            with target.open('rb') as fh:
                value = hashlib.file_digest(fh, 'sha256').hexdigest()
            if value != digest.hexdigest():
                raise IsolationError('required input SHA256 mismatch')
            return value
    return None


def populate(dest, selected, required_dirs, skipped, active):
    files = size = 0
    cdn, gate = {}, {}
    inert = {PEER_LUA_SOURCE: PEER_LUA_COPY, FETCH_SOURCE: FETCH_COPY,
             PATCH_ACTIVE_LUA_SOURCE: PATCH_ACTIVE_LUA_COPY}
    with ExitStack() as stack:
        active = set(active)
        for rel in sorted(required_dirs | {Path('.tmp')}):
            ensure_pinned(dest / rel, stack, active)
        for rel in sorted(selected | {Path(p) for p in CDN_INPUTS | GATE_INPUTS}):
            name = rel.as_posix()
            required = name in CDN_INPUTS or name in GATE_INPUTS or name in inert
            info = source_info(ROOT, rel, skipped)
            if info is None or not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                if required:
                    raise IsolationError(f'missing or unsafe required input: {name}')
                if info is not None:
                    skipped[name] = 'not a regular file' if not stat.S_ISREG(info.st_mode) else 'over 64 MiB'
                continue
            # Android Python and tools are source inputs only, not copy entrypoints.
            is_android_source = (rel.parts[:5] == ('android-server', 'app', 'src', 'main', 'python')
                                 or rel.parts[:2] == ('android-server', 'tools'))
            is_cli = rel.suffix.casefold() in {'.py', '.pyw', '.sh', '.bat', '.cmd', '.ps1', '.exe', '.dll', '.com', '.jar'}
            target = dest / inert.get(name, name + '.source' if is_android_source and is_cli else name)
            ensure_pinned(target.parent, stack, active)
            try:
                with ExitStack() as source_handles:
                    pin_source_directories((ROOT / rel).parent, source_handles)
                    source_handles.enter_context(pinned(ROOT / rel, directory=False))
                    digest = copy_regular(ROOT / rel, target, info, verify=required)
            except (IsolationError, OSError) as exc:
                raise IsolationError(f'cannot copy {name}: {exc}') from exc
            if name in CDN_INPUTS:
                cdn[name] = digest
            if name in GATE_INPUTS:
                gate[name] = digest
            files += 1
            size += info.st_size
        output = {'files': files, 'bytes': size,
                  'skipped': [{'path': path, 'reason': why} for path, why in sorted(skipped.items())]}
        marker = {'source': str(ROOT), **output, 'cdn_inputs': cdn, 'gate_inputs': gate}
        with (dest / MARKER).open('x', encoding='utf-8') as fh:
            fh.write(json_line(marker) + '\n')
        return output


def create(dest):
    skipped = {}
    selected, required_dirs = manifest(ROOT, skipped)
    with ExitStack() as ancestors:
        active = set()
        for directory in reversed(dest.parents):
            if directory == dest.parent:
                directory.mkdir(exist_ok=True)
            ancestors.enter_context(pinned(directory))
            active.add(directory)
        if os.path.lexists(dest):
            remove_existing_copy(dest, ROOT)
        return populate_new(dest, selected, required_dirs, skipped, active)


def remove_existing_copy(dest, source):
    # The parent chain is already pinned; retain the root's delete handle and
    # keep the same marker file handle through validation and tree preflight.
    with pinned(dest, delete=True) as old:
        if copy_origin(dest) != source:
            raise IsolationError('refusing to remove a directory not marked as this repository copy')
        marker = dest / MARKER
        with pinned(marker, directory=False), marker.open('rb') as fh:
            read_copy_marker(dest, fh)
            verify_delete_tree(dest)
        remove_pinned_tree(dest, handle=old)


def populate_new(dest, selected, required_dirs, skipped, active):
    dest.mkdir(exist_ok=False)
    created = dest.lstat()
    # Keep this very handle through cleanup; never reopen a same-name root
    # for deletion. Failed acquisition or an identity mismatch leaves it alone.
    with pinned(dest, delete=True) as owned:
        if not os.path.samestat(created, dest.lstat()):
            raise IsolationError('new destination was replaced before pinning')
        try:
            return populate(dest, selected, required_dirs, skipped, active | {dest})
        except BaseException:
            verify_delete_tree(dest)
            remove_pinned_tree(dest, handle=owned)
            raise


def regular_digest(path, info):
    with ExitStack() as source_handles:
        pin_source_directories(path.parent, source_handles)
        source_handles.enter_context(pinned(path, directory=False))
        fh = source_handles.enter_context(path.open('rb'))
        check_open_source(fh, info)
        value = hashlib.file_digest(fh, 'sha256').hexdigest()
        check_open_source(fh, info)
        return value


def snapshot(*, include_paths=False, all_regular_bytes=False, root=ROOT):
    digest = hashlib.sha256()
    skipped = {}
    paths, regular = {}, {}
    n = 0
    for name in ('server/content', 'server/data'):
        for rel, info in walk(root, Path(name), skipped,
                              descend=lambda p: p.parent.as_posix() != 'server/data/cdn'):
            if stat.S_ISDIR(info.st_mode) and rel.parent.as_posix() == 'server/data/cdn':
                continue
            row = (rel.as_posix(), info.st_mode, info.st_ino, info.st_dev, info.st_nlink,
                   info.st_size, info.st_mtime_ns, info.st_ctime_ns, getattr(info, 'st_file_attributes', 0))
            digest.update(json_line(row).encode('ascii') + b'\n')
            if include_paths:
                paths[row[0]] = row[1:]
            if all_regular_bytes and stat.S_ISREG(info.st_mode):
                regular[row[0]] = regular_digest(root / rel, info)
            n += 1
    digest.update(json_line(skipped).encode('ascii'))
    keys = {}
    for name in KEY_FILES:
        rel = Path(name)
        if all_regular_bytes:
            keys[name] = regular.get(name)
        else:
            info = source_info(root, rel, {})
            keys[name] = None if info is None or not stat.S_ISREG(info.st_mode) else regular_digest(root / rel, info)
    summary = {'entries': n, 'inventory_sha256': digest.hexdigest(), 'key_sha256': keys}
    if include_paths:
        summary['paths'] = paths
        summary['skipped_paths'] = skipped
    if all_regular_bytes:
        if skipped:
            raise IsolationError('cannot fingerprint unsafe or missing host inputs: ' + ', '.join(sorted(skipped)))
        summary['all_regular_sha256'] = regular
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dest')
    mode.add_argument('--snapshot', action='store_true')
    args = parser.parse_args()
    try:
        if Path.cwd() != ROOT or not stat.S_ISDIR(plain_path(ROOT).st_mode):
            raise IsolationError('run from the source repository root')
        if not stat.S_ISDIR(plain_path(ROOT / '.tmp').st_mode):
            raise IsolationError('source .tmp must be a plain directory')
        plain_path(ROOT / '.git')
        print(json_line(snapshot() if args.snapshot else create(destination(ROOT, args.dest))))
    except (OSError, ValueError, IsolationError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'isolation copy: {exc}\n')


if __name__ == '__main__':
    main()
