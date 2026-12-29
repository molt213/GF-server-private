"""Fail closed unless this file belongs to a physical test copy."""
import json
import os
from pathlib import Path
import stat

ROOT = Path(__file__).absolute().parents[1]
MARKER = '.isolation-copy.json'


class IsolationError(AssertionError):
    pass


def linked(info):
    return bool(stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1))


def plain_path(path):
    """Inspect each component before touching the next one; never resolve links."""
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if linked(info):
            raise IsolationError(f'linked or redirected path: {part}')
    return info


def copy_location(root):
    if (root.parent.name != 'isolated' or root.parent.parent.name != '.tmp'
            or any(p.name == 'isolated' and p.parent.name == '.tmp' for p in root.parent.parents)):
        raise IsolationError('copy must be a single named child of .tmp/isolated')
    return root.parents[2]


def copy_origin(root):
    """Validate a copy's location without accessing source data."""
    if not stat.S_ISDIR(plain_path(root).st_mode):
        raise IsolationError('copy root is not a directory')
    if os.path.lexists(root / '.git'):
        raise IsolationError('test entry cannot run in a Git worktree')
    source = copy_location(root)
    git_entry = plain_path(source / '.git')
    if not (stat.S_ISDIR(git_entry.st_mode) or stat.S_ISREG(git_entry.st_mode)):
        raise IsolationError('copy has no source Git worktree')
    marker = root / MARKER
    info = plain_path(marker)
    if not stat.S_ISREG(info.st_mode) or info.st_size > 4 * 1024 * 1024:
        raise IsolationError('invalid copy marker file')
    return source


def read_copy_marker(root, fh):
    """Validate the complete marker from the caller's open regular file."""
    from test_copy_inputs import CDN_INPUTS, GATE_INPUTS

    path = root / MARKER
    info = os.fstat(fh.fileno())
    if (linked(info) or not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 4 * 1024 * 1024
            or not os.path.samestat(info, plain_path(path))):
        raise IsolationError('invalid copy marker file')
    try:
        data = json.loads(fh.read(4 * 1024 * 1024 + 1).decode('utf-8'))
    except (UnicodeError, ValueError) as exc:
        raise IsolationError('invalid copy marker JSON') from exc
    if (not isinstance(data, dict) or data.keys() != {'source', 'files', 'bytes', 'skipped', 'cdn_inputs', 'gate_inputs'}
            or data['source'] != str(copy_location(root))
            or any(type(data[key]) is not int or data[key] <= 0 for key in ('files', 'bytes'))
            or not isinstance(data['skipped'], list)):
        raise IsolationError('invalid copy marker inventory or source root')
    for row in data['skipped']:
        if (not isinstance(row, dict) or row.keys() != {'path', 'reason'}
                or not all(isinstance(v, str) and v for v in row.values())
                or Path(row['path']).anchor or '..' in Path(row['path']).parts):
            raise IsolationError('invalid copy marker skipped record')
    for key, expected in (('cdn_inputs', CDN_INPUTS), ('gate_inputs', GATE_INPUTS)):
        rows = data[key]
        if (not isinstance(rows, dict) or rows.keys() != expected.keys()
                or any(not isinstance(v, str) or len(v) != 64 or any(c not in '0123456789abcdef' for c in v)
                       for v in rows.values())):
            raise IsolationError('invalid copy marker input digests')
    return data


def copy_source(root):
    source = copy_origin(root)
    with (root / MARKER).open('rb') as fh:
        read_copy_marker(root, fh)
    return source


def local_regular(root, path, *, missing=False):
    path = Path(path)
    if '..' in path.parts or not path.is_absolute() or not path.is_relative_to(root) or path == root:
        raise IsolationError('path is outside the test copy')
    parent = path.parent
    # A missing suffix is legitimate for some outputs. Inspect every existing
    # ancestor before touching the next one, including dangling links.
    while True:
        try:
            info = plain_path(parent)
        except FileNotFoundError:
            if not missing or parent == root:
                raise
            parent = parent.parent
            continue
        if not stat.S_ISDIR(info.st_mode):
            raise IsolationError('copy-local path parent must be a directory')
        break
    try:
        info = plain_path(path)
    except FileNotFoundError:
        if missing:
            return None
        raise
    if not stat.S_ISREG(info.st_mode):
        raise IsolationError('copy-local path must be a regular file')
    return info


def check_plain_tree(root):
    """Check a copied tree top down before any business module can use it."""
    if not stat.S_ISDIR(plain_path(root).st_mode):
        raise IsolationError(f'expected a copy directory: {root}')
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                # Windows DirEntry.stat() does not report st_nlink reliably.
                info = os.lstat(entry.path)
                if linked(info):
                    raise IsolationError(f'linked or redirected copy entry: {entry.path}')
                if stat.S_ISDIR(info.st_mode):
                    pending.append(entry.path)
                elif not stat.S_ISREG(info.st_mode):
                    raise IsolationError(f'not a plain copy file: {entry.path}')


def require_isolated_root(expected=None):
    root = Path(__file__).absolute().parents[1]
    if expected is not None and Path(expected) != root:
        raise IsolationError('test entry is not from its guarded copy')
    try:
        copy_source(root)
        tmp = root / '.tmp'
        # Check mutable data and import trees before any code may access them.
        # This rejects preexisting substitutions, not concurrent hostile edits.
        for name in ('server', 'tools', '.tmp'):
            check_plain_tree(root / name)
        # Some battle diagnostics write relative to the copy cwd, not server/.
        # lstat the entry even for a dangling junction; never resolve a target.
        logs = root / 'logs'
        try:
            logs.lstat()
        except FileNotFoundError:
            pass
        else:
            check_plain_tree(logs)
    except (OSError, ValueError) as exc:
        raise IsolationError(f'invalid test copy: {exc}') from exc
    os.environ.update(TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp))
    return root
