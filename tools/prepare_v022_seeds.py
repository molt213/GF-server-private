"""Prepare two independent release seed ZIPs, never from the server tree."""
import argparse
from contextlib import ExitStack, contextmanager
import ctypes
from ctypes import wintypes
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4
import zipfile

ROOT = Path('D:/claude/gf/gfserver')
NEW = '.tmp/pr3-190318-verified-01/new/OfficialInitial-sanitized.gfsave.zip'
APK = '.tmp/relfix/app-debug.apk'
OUT = '.tmp/v022-seeds'
SOURCES = {
    NEW: (23937, '82187bbf535300d42233e9a57d516b43680edd7349da163c7f85aecaf3508b0f'),
    APK: (374553055, '8a9a8e91f18d9e7c2931918d8558690e62168e09f43e15c28463293b94dcb6bd'),
}
L1, MAIL, FRIENDS, META = 'content/player/l1.json', 'content/player/mail.json', 'data/friends.json', 'meta.json'
SAVE_MEMBERS = {L1, MAIL, FRIENDS}
NEW_LAYOUT = {L1: 155274, MAIL: 32096, FRIENDS: 2, META: 843}
NEW_SCHEMA = 'b2964db1c3fd0448946a1ac81142c559941a0fa6f61d508fa441d2731e477a52'
OLD_SCHEMA = '4ac6206668a015686d9d98840e7ce271fa237f717acf35f93e7ddff258d9ed9c'
SEED_NAMES = ('new.seed.zip', 'legacy.seed.zip')
RELEASE_SEEDS = dict(zip(SEED_NAMES, (
    '6e03a5b95815cb9ae25717762aa579bc9523f830c10bef6e878e3bfb74ce5d11',
    '1dbed584dc533842c11670a5f2a4d99ea6757ab17b443e9772ad4496a919f404',
)))

MAIL_KEYS = frozenset('''ammo bp_pay chip code coins commander_uniform content core end_time
    equip_ids fairy_ids furniture gem gem_pay gift gun_id id if_locked if_read if_received item_ids
    mp mre part remark sangvis skin start_time sub_id title type user_exp user_id vehicle_component'''.split())
CONTACT = re.compile(r'https?://|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d)', re.I)


class SeedError(ValueError):
    """An invalid contract, reported without echoing payload data."""


def need(condition, reason):
    if not condition:
        raise SeedError(reason)


def decimal(text):
    return type(text) is str and text.isascii() and text.isdecimal() and len(text) <= 16


def validate_mail(rows, owner, *, real_codes):
    need(isinstance(rows, list) and len(rows) == 30, 'initial mailbox must contain 30 rows')
    seen = set()
    for row in rows:
        need(type(row) is dict and row.keys() == MAIL_KEYS, 'initial mail row schema mismatch')
        need(all(type(row[k]) is str for k in MAIL_KEYS - {'if_locked'})
             and type(row['if_locked']) is int and row['if_locked'] == 0
             and row['if_read'] == row['if_received'] == '0', 'initial mail state mismatch')
        need(decimal(row['id']) and int(row['id']) > 0 and int(row['id']) not in seen,
             'initial mail ID invalid or duplicate')
        seen.add(int(row['id']))
        need(decimal(row['start_time']) and decimal(row['end_time'])
             and int(row['start_time']) < int(row['end_time']), 'initial mail interval mismatch')
        need(not any(CONTACT.search(row[k]) for k in ('title', 'content', 'remark')),
             'initial mail text needs privacy review')
    need(sum(row['user_id'] == owner for row in rows) == 1
         and sum(row['user_id'] == '0' for row in rows) == 29
         and sum(bool(row['code']) for row in rows) == (12 if real_codes else 0), 'initial mail scope mismatch')
    need(all(row['type'] in ('6', '14') and (row['user_id'] == owner) == (row['type'] == '14')
             and (not row['code'] or row['type'] == '6') for row in rows), 'initial mail ownership or type mismatch')


def sanitize_mail(rows, owner):
    """Preserve the attachment row, including the now-empty string field."""
    validate_mail(rows, owner, real_codes=True)
    return [dict(row, code='') for row in rows]


def sanitize_old(data):
    """Remove known account-state fields, not collectable signs or NPC bonds."""
    ui, fi = data['user_info'], data['user_friend_info']
    return dict(data, authentication_url='', friend_with_user_info=[],
                user_info=dict(ui, sign='', open_id='', app_guard_id='', app_guard_num='0',
                               channel_id='', is_bind='0'),
                user_friend_info=dict(fi, intro=''))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')


def parse(raw):
    def pairs(items):
        d = {}
        for key, value in items:
            need(key not in d, 'duplicate JSON key')
            d[key] = value
        return d

    def reject_constant(_):
        raise SeedError('non-JSON number')

    return json.loads(raw.decode('utf-8'), object_pairs_hook=pairs, parse_constant=reject_constant)


def text_id(value):
    return str(value) if type(value) in (int, str) else ''


def checked_l1(data, *, new):
    need(type(data) is dict and sha('\n'.join(sorted(data)).encode()) == (NEW_SCHEMA if new else OLD_SCHEMA),
         'L1 top-level schema mismatch')
    ui, fi = data['user_info'], data['user_friend_info']
    need(type(ui) is dict and type(fi) is dict, 'L1 profile schema mismatch')
    owner = text_id(ui['id'])
    need(decimal(owner) and int(owner) > 0 and text_id(ui['user_id']) == text_id(fi['f_userid']) == owner
         and ui['name'] == fi['name'] == '指挥官' and str(fi['f_zoneid']) == '1000', 'L1 identity not anonymous')
    need(data['friend_with_user_info'] == [], 'L1 contains relationship rows')
    need(not data.get('_mail_attachment_pending'), 'L1 includes outstanding attachment receipts')
    guns, missions = data['gun_with_user_info'], data['mission_with_user_info']
    need(type(guns) is list and type(missions) is list and all(type(r) is dict for r in guns + missions),
         'L1 progress rows malformed')
    need(len(guns) == (3 if new else 361) and len({text_id(r['id']) for r in guns}) == len(guns)
         and all(decimal(text_id(r['id'])) and int(r['id']) > 0 and decimal(text_id(r['gun_id']))
                 and int(r['gun_id']) > 0 and text_id(r['user_id']) == owner for r in guns), 'L1 gun progress mismatch')
    need(len({text_id(r['mission_id']) for r in missions}) == len(missions)
         and all(decimal(text_id(r['mission_id'])) and decimal(r['win_counter']) for r in missions)
         and sum(int(r['win_counter']) > 0 for r in missions) == (0 if new else 1732), 'L1 campaign progress mismatch')
    if new:
        need(ui['lv'] == '1' and ui['experience'] == '0' and len({r['gun_id'] for r in guns}) == 3,
             'initial progress mismatch')
    return owner


# Fixed, independently audited inputs. Keep local progress IDs, not foreign account references.
OWNER_KEYS = frozenset(('uid', 'user_id', 'owner_id', 'f_userid', 'owner_user_id',
                        'target_user_id', 'friend_id', 'friend_uid', 'to_user_id', 'from_user_id'))
PRIVATE_KEYS = frozenset(('authentication_url', 'open_id', 'openid', 'union_id', 'unionid',
                          'password', 'passwd', 'pwd', 'access_token', 'refresh_token', 'token',
                          'secret', 'client_secret', 'api_key', 'private_key', 'authorization', 'cookie',
                          'phone', 'phone_number', 'email', 'email_address', 'mobile', 'device_id',
                          'imei', 'qq', 'wechat', 'account', 'account_id', 'username', 'app_guard_id', 'intro'))
EMPTY = (None, '', '0', 0, [], {})


def audit_l1(data, owner):
    def walk(value, trail):
        if type(value) is dict:
            for key, child in value.items():
                name = key.casefold()
                here = trail + (name,)
                need((name not in PRIVATE_KEYS and here != ('user_info', 'sign')) or child in EMPTY,
                     'L1 includes private fields')
                need(name not in OWNER_KEYS or child in EMPTY or text_id(child) == owner,
                     'L1 contains non-local account references')
                walk(child, here)
        elif type(value) is list:
            for item in value:
                walk(item, trail)
        elif type(value) is str:
            need(not CONTACT.search(value), 'L1 includes contact or external link text')

    walk(data, ())


def member_info(z, name, limit, *, exact=None):
    matches = [i for i in z.infolist() if i.filename.casefold() == name.casefold()]
    need(len(matches) == 1, 'ZIP member missing or duplicated')
    i = matches[0]
    need(i.filename == i.orig_filename == name and not i.is_dir() and i.flag_bits & ~0x808 == 0
         and stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG)
         and i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
         and 0 < i.compress_size <= limit and 0 < i.file_size <= limit
         and (exact is None or i.file_size == exact), 'ZIP member outside contract')
    return i


def read_member(z, name, limit, *, exact=None):
    i = member_info(z, name, limit, exact=exact)
    with z.open(i) as file:
        data = file.read(i.file_size + 1)  # Check CRC and EOF on the selected member only.
    need(len(data) == i.file_size, 'ZIP member short read')
    return data


def check_meta(meta, raw, objects, owner):
    need(type(meta) is dict and meta.keys() == {
        'created_local', 'created_utc', 'file_count', 'files', 'format', 'friends_included',
        'merge', 'normalize', 'pack_name', 'source', 'total_bytes', 'uid', 'validate'}, 'source metadata schema mismatch')
    need(meta['format'] == 'gfsave-1' and meta['source'] in ('local', 'snapshot', 'local+b')
         and text_id(meta['uid']) == owner and meta['friends_included'] is True
         and type(meta['file_count']) is int and meta['file_count'] == 3
         and type(meta['total_bytes']) is int and meta['total_bytes'] == sum(len(raw[k]) for k in SAVE_MEMBERS),
         'source metadata package mismatch')
    utc, local = (datetime.fromisoformat(meta[key]) for key in ('created_utc', 'created_local'))
    need(utc.tzinfo is not None and local.tzinfo is not None and utc == local, 'source metadata timestamp mismatch')
    saved = meta['files']
    need(type(saved) is dict and saved.keys() == SAVE_MEMBERS, 'source metadata file set mismatch')
    for key in SAVE_MEMBERS:
        value = saved[key]
        need(type(value) is dict and value.keys() == {'sha256', 'bytes', 'count', 'origin'}
             and type(value['bytes']) is int and value['bytes'] == len(raw[key])
             and type(value['count']) is int and value['count'] == len(objects[key])
             and value['sha256'] == sha(raw[key]), 'source metadata entry mismatch')
    findings = meta['validate']
    need(type(findings) is dict and findings['baseline_key_count'] == 83
         and findings['baseline_missing'] == findings['errors'] == [], 'source metadata baseline mismatch')


def new_members(file):
    with zipfile.ZipFile(file) as z:
        need(len(z.infolist()) == len(NEW_LAYOUT)
             and {i.filename for i in z.infolist()} == NEW_LAYOUT.keys(), 'new ZIP allowlist mismatch')
        raw = {name: read_member(z, name, 192 * 1024, exact=size) for name, size in NEW_LAYOUT.items()}
    objects = {name: parse(blob) for name, blob in raw.items()}
    l1, mail, friends = (objects[n] for n in (L1, MAIL, FRIENDS))
    owner = checked_l1(l1, new=True)
    audit_l1(l1, owner)
    check_meta(objects[META], raw, objects, owner)
    need(friends == [], 'initial friends snapshot not empty')
    # checked_l1 forbids pending receipts; receipts refer to the full mail row.
    sanitized = encode(sanitize_mail(mail, owner))
    copied = parse(sanitized)
    need(len(copied) == len(mail) and all(a.keys() == b.keys() and b['code'] == ''
         and all(b[k] == a[k] for k in a if k != 'code') for a, b in zip(mail, copied)),
         'mail conversion changed an attachment, body, owner or state')
    return owner, {L1: raw[L1], MAIL: sanitized, FRIENDS: raw[FRIENDS]}


def legacy_members(file):
    with zipfile.ZipFile(file) as outer:
        need(len(outer.infolist()) == 56, 'legacy APK central directory mismatch')
        nested = read_member(outer, 'assets/server.zip', 170 * 1024 * 1024, exact=168438380)
    with zipfile.ZipFile(io.BytesIO(nested)) as z:
        need(len(z.infolist()) == 732, 'legacy server ZIP central directory mismatch')
        raw = read_member(z, L1, 3 * 1024 * 1024, exact=2052376)
    initial = parse(raw)
    need(initial['user_info']['sign'] == '', 'legacy input is not the anonymous example')
    converted = sanitize_old(initial)
    owner = checked_l1(converted, new=False)
    audit_l1(converted, owner)
    need(all(converted[k] == initial[k] for k in ('gun_with_user_info', 'mission_with_user_info',
         'sangvis_with_user_info', 'fetter_with_user')), 'legacy conversion changed progress rows')
    return owner, {L1: encode(converted), MAIL: b'[]', FRIENDS: b'[]'}


def seed_zip(members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for name in sorted(members):
            zi = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            zi.create_system = 3
            zi.external_attr = (stat.S_IFREG | 0o644) << 16
            # Stored output keeps byte-level reproducibility across zlib versions.
            z.writestr(zi, members[name])
    return out.getvalue()


def windows_move_new(handle, destination):
    """Move the actual open directory to a new name; never replace a target."""
    class RenameInfo(ctypes.Structure):
        _fields_ = [('flags', wintypes.DWORD), ('root', wintypes.HANDLE),
                    ('length', wintypes.DWORD), ('name', wintypes.WCHAR * (len(str(destination)) + 1))]
    info = RenameInfo(0, None, len(str(destination).encode('utf-16-le')), str(destination))
    api = ctypes.WinDLL('kernel32', use_last_error=True).SetFileInformationByHandle
    api.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    api.restype = wintypes.BOOL
    if not api(handle, 3, ctypes.byref(info), ctypes.sizeof(info)):  # FileRenameInfo
        raise ctypes.WinError(ctypes.get_last_error())


def pin_directories(stack, path):
    from test_copy_fs import pinned

    for parent in (*reversed(path.parents), path):
        stack.enter_context(pinned(parent))


@contextmanager
def locked_source(rel):
    from test_copy_fs import pinned

    size, expected = SOURCES[rel]
    path = ROOT / rel
    with ExitStack() as stack:
        pin_directories(stack, path.parent)
        stack.enter_context(pinned(path, directory=False))
        file = stack.enter_context(path.open('rb'))
        current = os.fstat(file.fileno())
        need(os.path.samestat(current, path.lstat()) and stat.S_ISREG(current.st_mode)
             and current.st_nlink == 1 and current.st_size == size, 'source size or identity mismatch')
        need(hashlib.file_digest(file, 'sha256').hexdigest() == expected, 'source digest mismatch')
        file.seek(0)
        yield file


def rebuild():
    with locked_source(NEW) as file:
        new_owner, new = new_members(file)
    with locked_source(APK) as file:
        old_owner, old = legacy_members(file)
    need(new_owner != old_owner, 'seed owner collision')
    return dict(zip(SEED_NAMES, map(seed_zip, (new, old))))


def publish(seeds):
    from test_copy_fs import mark_delete, pinned

    target = ROOT / OUT
    tmp = target.parent / ('.v022-seeds-' + uuid4().hex)
    with ExitStack() as stack:
        pin_directories(stack, target.parent)
        need(not os.path.lexists(target), 'candidate destination already exists; not overwritten')
        tmp.mkdir(exist_ok=False)
        initial = tmp.lstat()
        with pinned(tmp, delete=True) as handle:
            need(os.path.samestat(initial, tmp.lstat()), 'staging directory changed')
            written = {}
            try:
                for name, data in seeds.items():
                    path = tmp / name
                    with path.open('xb') as file:
                        written[path] = os.fstat(file.fileno())
                        file.write(data)
                        file.flush()
                        os.fsync(file.fileno())
                for path, original in written.items():
                    with pinned(path, directory=False):
                        need(os.path.samestat(original, path.lstat()), 'staged file identity changed')
                need(set(tmp.iterdir()) == written.keys(), 'unexpected staging entry')
                # NTFS disallows renaming a directory with child handles that deny deletion.
                # The directory and ancestors remain pinned; the move follows no child.
                windows_move_new(handle, target)
            except BaseException:
                # Delete only the entries this invocation actually created, by handle.
                for path, original in written.items():
                    with pinned(path, directory=False, delete=True) as owned:
                        need(os.path.samestat(original, path.lstat()), 'refusing to delete a replaced entry')
                        mark_delete(owned)
                mark_delete(handle)
                raise


def read_candidate():
    from test_copy_fs import pinned

    target = ROOT / OUT
    with ExitStack() as stack:
        pin_directories(stack, target)
        need({p.name for p in target.iterdir()} == set(SEED_NAMES), 'candidate file allowlist mismatch')
        result = {}
        for name in SEED_NAMES:
            path = target / name
            stack.enter_context(pinned(path, directory=False))
            with path.open('rb') as file:
                info = os.fstat(file.fileno())
                need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size < 3 * 1024 * 1024,
                     'candidate size or type mismatch')
                result[name] = file.read(info.st_size + 1)
                need(len(result[name]) == info.st_size, 'candidate size changed')
        return result


def verify_candidate(seeds):
    need(seeds.keys() == RELEASE_SEEDS.keys(), 'seed pair missing or unexpected')
    owners = []
    for name, data in seeds.items():
        need(sha(data) == RELEASE_SEEDS[name], 'seed digest mismatch')
        new = name == SEED_NAMES[0]
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            need(len(z.infolist()) == 3 and {i.filename for i in z.infolist()} == SAVE_MEMBERS,
                 'seed ZIP allowlist mismatch')
            members = {key: read_member(z, key, 3 * 1024 * 1024 if key == L1 else 65536)
                       for key in SAVE_MEMBERS}
        need(seed_zip(members) == data, 'seed ZIP not a canonical data-only archive')
        l1 = parse(members[L1])
        owner = checked_l1(l1, new=new)
        owners.append(owner)
        audit_l1(l1, owner)
        need(parse(members[FRIENDS]) == [], 'seed friends not explicitly empty')
        mail = parse(members[MAIL])
        if new:
            validate_mail(mail, owner, real_codes=False)
        else:
            need(mail == [] and sanitize_old(l1) == l1, 'legacy seed still has private or supplemental state')
    need(len(set(owners)) == 2, 'seed owner collision')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('build', 'reproduce', 'verify'))
    args = parser.parse_args()
    if os.name != 'nt' or Path.cwd() != ROOT or Path(__file__).absolute().parent != ROOT / 'tools':
        parser.exit(2, 'run the seed tool in its Windows source repository root\n')
    sys.path.insert(0, str(ROOT / 'tools'))
    try:
        if args.mode == 'build':
            seeds = rebuild()
            verify_candidate(seeds)
            publish(seeds)
        seeds = read_candidate()
        verify_candidate(seeds)
        if args.mode == 'reproduce':
            need(seeds == rebuild(), 'seed reproduction mismatch')
        for name in SEED_NAMES:
            print(f'{OUT}/{name} bytes={len(seeds[name])} sha256={sha(seeds[name])}')
    except SeedError as exc:
        parser.exit(1, f'seeds: {exc}\n')
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, AssertionError,
            RuntimeError, zipfile.BadZipFile) as exc:
        # No archive text, archive member names or account identifiers in diagnostics.
        parser.exit(1, f'seeds: input or filesystem rejected ({type(exc).__name__})\n')


if __name__ == '__main__':
    main()
