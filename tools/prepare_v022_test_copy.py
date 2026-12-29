"""Host-only preparation for a fresh v0.2.2 physical test copy; no CLI."""
from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import stat
import sys

if __name__ == '__main__':
    raise SystemExit('call prepare from the reviewed outer copy builder process')

from make_test_isolation import ROOT, destination, pin_source_directories
from test_copy_fs import pinned
from test_copy_inputs import CDN_INPUTS, GATE_INPUTS
from test_isolation import MARKER, IsolationError, copy_origin, linked, read_copy_marker

_REPOSITORY = Path('D:/claude/gf/gfserver')
_QUARANTINE = '.v022-runtime-quarantine'
_L1 = 'server/content/player/l1.json'
_RUNTIME = (
    _L1, 'server/content/player/l1.json.tmp', 'server/content/player/l1.changes.log',
    'server/content/player/mail.json', 'server/content/player/mail.json.tmp',
    'server/content/player/mission_reward_ledger.json',
    'server/content/player/mission_reward_ledger.json.tmp',
    'server/data/battle_state.json', 'server/data/battle_state.json.tmp',
    'server/data/events_state.json', 'server/data/friends.json',
    'server/data/friend_state.json', 'server/data/friend_state.json.tmp',
    'server/data/career_claim_ledger.json', 'server/data/daily_quest_state.json',
    'server/data/daily_quest_state.json.tmp', 'server/data/quest_claim_ledger.json',
    'server/data/quest_claim_ledger.tmp', 'server/data/outfit_rate.json',
    'server/data/outfit_rate.json.tmp', 'server/data/_mall_sample_response.json',
    'server/data/_mall_keep_token', 'server/data/_mall_ab.json',
    'server/.account-slots/generation',
    'server/data/cdn/android_dedup.json', 'server/data/cdn/android_dedup.json.tmp',
    'server/data/cdn/android_dedup.plan.json', 'server/data/cdn/android_dedup.plan.json.tmp',
    'server/data/cdn/android_dedup.progress.json', 'server/data/cdn/android_dedup.progress.json.tmp',
)
_EVENT_DIR = 'server/data/.event-stc'
_EVENT_NAMES = re.compile(r'(?:head\.json|(?:head|build|zip)\.tmp|[0-9a-f]{64}\.zip)', re.ASCII | re.IGNORECASE)
_FIXED = frozenset(name.casefold() for name in CDN_INPUTS | GATE_INPUTS)
_SENTINEL = b'{"user_info":{"id":"42"}}\n'  # Same minimal synthetic schema as the historical handoff.


def _lstat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _regular(info):
    return info is not None and stat.S_ISREG(info.st_mode) and not linked(info)


def _pin_dir(path, stack, parents):
    if path not in parents:
        if not _pin_dir(path.parent, stack, parents):
            return False
        info = _lstat(path)
        if info is None:
            return False
        if linked(info) or not stat.S_ISDIR(info.st_mode):
            raise IsolationError('unsafe runtime directory')
        stack.enter_context(pinned(path))
        parents.add(path)
    return True


def _select_files(dest, stack, parents):
    paths = [dest / rel for rel in _RUNTIME]
    events = dest / _EVENT_DIR
    if _pin_dir(events, stack, parents):
        with os.scandir(events) as entries:
            paths.extend(events / name for name in sorted(entry.name for entry in entries
                                                           if _EVENT_NAMES.fullmatch(entry.name)))
    selected = []
    for source in paths:
        rel = source.relative_to(dest).as_posix().casefold()
        if rel in _FIXED or source.suffix.casefold() == '.source':
            raise IsolationError('runtime selection overlaps protected input')
        if not _pin_dir(source.parent, stack, parents):
            continue  # A fresh copy may omit this branch. Never retrieve it from the host.
        info = _lstat(source)
        if info is None:
            continue
        if not _regular(info):
            raise IsolationError('unsafe runtime file')
        handle = stack.enter_context(pinned(source, directory=False, delete=True))
        if not os.path.samestat(info, source.lstat()):
            raise IsolationError('runtime file changed before it could be pinned')
        selected.append((source, info, handle))
    return selected


def _rename_noreplace(handle, target):
    # Windows FileRenameInfo on the very handle vetted by pinned(); never
    # reopen the source by name, replace an existing target, or fall back to copy.
    class RenameInfo(ctypes.Structure):
        _fields_ = [('Flags', wintypes.DWORD), ('RootDirectory', wintypes.HANDLE),
                    ('FileNameLength', wintypes.DWORD), ('FileName', wintypes.WCHAR * 1)]

    name = str(target).encode('utf-16-le')
    offset = RenameInfo.FileName.offset
    buffer = ctypes.create_string_buffer(max(ctypes.sizeof(RenameInfo), offset + len(name) + 2))
    record = RenameInfo.from_buffer(buffer)
    record.FileNameLength = len(name)  # Flags/RootDirectory stay zero; destination is absolute.
    ctypes.memmove(ctypes.addressof(buffer) + offset, name, len(name))
    rename = ctypes.WinDLL('kernel32', use_last_error=True).SetFileInformationByHandle
    rename.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    rename.restype = wintypes.BOOL
    if not rename(handle, 3, buffer, len(buffer)):  # FileRenameInfo
        raise ctypes.WinError(ctypes.get_last_error())


def prepare(dest, *, created):
    """Prepare once, just after make_test_isolation.create, before any test import.

    The outer caller owns an initially absent, exclusively controlled absolute
    destination and passes its immediate post-create lstat as ``created``.
    On any exception do not execute tests or retry in that copy; outer cleanup
    owns the whole copy, which can now contain partially quarantined files.
    """
    phase = 'provenance'
    try:
        if (os.name != 'nt' or not sys.flags.isolated or not sys.dont_write_bytecode
                or Path.cwd() != ROOT or ROOT != _REPOSITORY or not Path(dest).is_absolute()):
            raise IsolationError('run from the host repository with python -I -B')
        dest = destination(ROOT, dest)
        with ExitStack() as stack:
            pin_source_directories(dest, stack)
            if (not isinstance(created, os.stat_result) or not created.st_ino
                    or not stat.S_ISDIR(created.st_mode) or linked(created)
                    or not os.path.samestat(created, dest.lstat()) or copy_origin(dest) != ROOT):
                raise IsolationError('not the newly created test copy')
            marker = dest / MARKER
            stack.enter_context(pinned(marker, directory=False))
            read_copy_marker(dest, stack.enter_context(marker.open('rb')))

            phase = 'runtime preflight'
            quarantine = dest / _QUARANTINE  # Outside server/ and the fixed .tmp input directory.
            if _lstat(quarantine) is not None:
                raise IsolationError('copy has already been prepared or is not fresh')
            parents = {dest}
            l1 = dest / _L1
            if not _pin_dir(l1.parent.parent, stack, parents):
                raise IsolationError('required copy content directory is missing')
            selected = _select_files(dest, stack, parents)

            phase = 'quarantine'
            quarantine.mkdir(exist_ok=False)
            stack.enter_context(pinned(quarantine))
            for index, (source, expected, handle) in enumerate(selected):
                current = source.lstat()
                if not _regular(current) or not os.path.samestat(expected, current):
                    raise IsolationError('runtime file changed after preflight')
                target = quarantine / f'{index:03d}.held'
                _rename_noreplace(handle, target)
                moved = target.lstat()
                if not _regular(moved) or not os.path.samestat(expected, moved) or _lstat(source) is not None:
                    raise IsolationError('runtime rename did not isolate the same regular file')

            phase = 'synthetic L1'
            if not _pin_dir(l1.parent, stack, parents):
                l1.parent.mkdir(exist_ok=False)
                stack.enter_context(pinned(l1.parent))
            with l1.open('xb') as out:
                info = os.fstat(out.fileno())
                if not _regular(info) or not os.path.samestat(info, l1.lstat()):
                    raise IsolationError('synthetic L1 is not the new regular file')
                out.write(_SENTINEL)
                out.flush()
                os.fsync(out.fileno())
    except (OSError, ValueError, IsolationError) as exc:
        # Keep the failure visible without printing paths, original names, or marker data.
        raise IsolationError(f'v0.2.2 copy preparation failed at {phase} ({type(exc).__name__})') from None
