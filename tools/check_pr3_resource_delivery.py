"""Read-only PR #3 delivery preflight on the pinned 190330 baseline.

Run from the repository root with python -I -B. Checks only specified resource
members, never imports project modules, and neither extracts nor builds assets.

历史状态：本脚本固定校验 PR #3 的 190318→190330 交付 ZIP 与原 190330
基线（SHA-256、620 对象与旧 fileHash 均为该历史包实测值）。当前活跃合并
基线已推进到 190333（622 TextAsset/容器、新 Lua/图鉴），本脚本不删除、
不放宽，但不再作为 190333 活跃交付门禁；活跃基线由
tools/verify_resource_manifest.py 与 tools/regression_check.py 覆盖。
"""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import zipfile


ROOT = Path(__file__).absolute().parents[1]
CDN = ROOT / 'server/data/cdn'
ASSETS = ROOT / 'android-server/app/src/main/assets'
PR = ROOT / '.tmp/pr3-190318-verified-01/delta/GF-190318-incremental-resources.zip'
PR_SHA = 'a8f073569a7c8e98ef4086fc7734e3f5ce90e78d5c00d4e30ab3e8d0fd8f734f'
MANIFEST_SHA = '8bec5481e9792406e0ac4957020ffa6e1dab34d053a46964ec6bca41dc7806cb'
CAP = 8_000_000
# assetBundleName, hashString, resname, expected 190330 SHA-256, protocol fileHash
# Trust only the pinned SHA-256 bytes. Compare the legacy wire field as data;
# the client protocol still requires this field's original width and format.
ROWS = (
    ('asset_textlpatch', 'b8cda06cd1530368cc826d447442e1f7cd67f4f6',
     'b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch',
     '10f3fb10623d92945fb166fe09ea9b5cf7920a1c4b2d0ea46891691ee2a347aa',
     '0E-E3-8F-51-38-41-EC-1B-9A-4D-24-08-AE-C4-5D-66-2F-8C-3C-F3'),
    ('resource_avglanguage', 'c0040daac9716d977ae787990ca5eec7',
     'vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage',
     '963d49d1c69394d232825036d3efa04bc2cfe9ab5b74727122fd8c9fe1281d5e',
     '1B-BA-6A-52-4B-CD-6B-52-79-A6-13-41-B3-5D-F4-B4-77-3D-F9-16'),
)


def need(ok, message):
    if not ok:
        raise SystemExit(message)


def plain(path, limit):
    for p in (*reversed(path.parents), path):
        info = p.lstat()
        need(not stat.S_ISLNK(info.st_mode)
             and not (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
             'Refusing linked or redirected input')
    need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit,
         'Input type/size check failed')
    return path


def member(archive, key, limit=CAP):
    hits = [i for i in archive.infolist() if i.filename == key]
    need(len(hits) == 1 and not hits[0].is_dir() and 0 < hits[0].file_size <= limit,
         'ZIP member missing, duplicated or oversized')
    return archive.read(hits[0])  # CRC checked by zipfile; never extract.


def meta(data):
    return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def field(value):
    data = value.encode('ascii')
    return struct.pack('<I', len(data)) + data + b'\0' * (-len(data) % 4)


def verify_manifest(manifest, baseline):
    # Load only the SHA-256-pinned manifest. No asset payload is deserialized.
    import UnityPy

    objects = [obj for obj in UnityPy.load(manifest).objects
               if obj.type.name == 'MonoBehaviour' and 1_000_000 < obj.byte_size < 64_000_000]
    need(len(objects) == 1, 'Ambiguous manifest object')
    raw = objects[0].get_raw_data()
    need(raw[28:40] == field('ResData') and raw[44:56] == field('190330'),
         'Unexpected manifest name or version')
    for name, stem, alias, digest, file_hash in ROWS:
        exact = stem + name
        payload = baseline['android3060/' + exact + '.ab']
        need(meta(payload)['sha256'] == digest
             and payload == baseline['android3060/' + alias + '.ab'],
             'Baseline payload checksum/alias mismatch')
        row = b''.join(map(field, (name, alias, stem, file_hash)))
        row += struct.pack('<I', 1) + field(file_hash) + struct.pack('<I', 0)
        offsets = [match.start() for match in re.finditer(re.escape(row), raw)]
        need(len(offsets) == 1 and offsets[0] % 4 == 0, 'Unexpected manifest row')
        sizes = struct.unpack_from('<qq', raw, offsets[0] + len(row))
        need(sizes == (len(payload), len(payload)), 'Manifest payload lengths disagree')
        print(f'PR3_MANIFEST_ROW_OK {name} size={len(payload)} same_name={exact == alias}')


def verify_lua_metadata(payload):
    import UnityPy

    # Digest already pinned by verify_manifest. Read only container metadata;
    # do not read, decode or execute any TextAsset body.
    objects = UnityPy.load(payload).objects
    bundles = [obj for obj in objects if obj.type.name == 'AssetBundle']
    text_ids = {obj.path_id for obj in objects if obj.type.name == 'TextAsset'}
    need(len(bundles) == 1, 'Ambiguous active Lua container')
    mapping = bundles[0].read().m_Container
    need(len(mapping) == len(text_ids) == 620, 'Unexpected active Lua object count')
    root = 'assets/resources/dabao/luapatch/'
    for target in ('3060/connectioncontroller.lua.txt', 'patchlist.lua.txt'):
        hits = [entry.asset.m_PathID for name, entry in mapping if name.lower() == root + target]
        need(len(hits) == 1 and hits[0] in text_ids, 'Active Lua target mapping disagrees')
    print('PR3_BUNDLE_METADATA_OK containers=620 textassets=620 targets=2')


def verify_delivery(baseline):
    py = ast.parse(plain(ROOT / 'android-server/tools/make_assets.py', 160_000).read_bytes())
    code_extra, = (ast.literal_eval(node.value) for node in py.body
                   if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'CODE_EXTRA'
                                                           for t in node.targets))
    java = plain(ROOT / 'android-server/app/src/main/java/com/gfserver/phone/Payload.java', 160_000)
    java = java.read_text('utf-8').split('java.util.Set<String> CODE_EXTRA', 1)[1].split('));', 1)[0]
    index = json.loads(plain(ASSETS / 'code-extra-index.json', 16_000).read_bytes())['entries']
    need(len(code_extra) == 24 and code_extra == set(re.findall(r'"([^"\n]+)"', java)) == set(index),
         'CODE_EXTRA inventory disagrees')
    paths = {'data/cdn/' + name: meta(data) for name, data in baseline.items()}
    with zipfile.ZipFile(plain(ASSETS / 'server-code.zip', 235_000_000)) as archive:
        need(all(meta(member(archive, name)) == index[name] == row for name, row in paths.items()),
             'Code ZIP, index and CDN bytes disagree')
    config = 'data/cdn/ResConfigLocal'
    with zipfile.ZipFile(plain(ASSETS / 'server.zip', 235_000_000)) as archive:
        need(meta(member(archive, config)) == paths[config]
             and not (set(paths) - {config}) & set(archive.namelist()),
             'Bootstrap ZIP manifest or entry scope disagrees')
    print('PR3_DELIVERY_BASELINE_OK whitelist=24 code_members=4 bootstrap_manifest=1')


def main():
    need(Path.cwd() == ROOT, 'Run from the repository root')
    paths = ['ResConfigLocal']
    paths += list(dict.fromkeys('android3060/' + item + '.ab'
                               for name, stem, alias, _, _ in ROWS for item in (stem + name, alias)))
    baseline = {k: plain(CDN / k, CAP).read_bytes() for k in paths}
    need(meta(baseline[paths[0]])['sha256'] == MANIFEST_SHA, 'Unexpected baseline manifest checksum')
    backup = CDN / '_bak_android'
    if os.path.lexists(backup):
        info = backup.lstat()
        need(stat.S_ISDIR(info.st_mode)
             and not (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
             'Unsafe active Lua backup directory')
        need(not os.path.lexists(backup / 'active-lua-pair.pending'), 'Pending active Lua transaction')
    with plain(PR, CAP).open('rb') as stream:
        need(hashlib.file_digest(stream, 'sha256').hexdigest() == PR_SHA, 'Unexpected PR ZIP checksum')
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            need(sorted(archive.namelist()) == sorted(paths + ['manifest-190318.json']),
                 'Unexpected PR ZIP inventory')
            rows = json.loads(member(archive, 'manifest-190318.json', 10_000))['files']
            pr = {row['path']: (row['bytes'], row['sha256']) for row in rows}
            need(len(rows) == len(paths) and set(pr) == set(paths), 'Unexpected PR manifest inventory')
            data = [member(archive, path) for path in paths]
            need(all((len(value), meta(value)['sha256']) == pr[path] and value != baseline[path]
                     for path, value in zip(paths, data)) and data[2] == data[3],
                 'PR payload metadata, difference or AVG names disagree')
    print(f'PR3_BYTES_OK archive={[len(x) for x in data]} baseline={[len(baseline[k]) for k in paths]}')
    verify_manifest(baseline[paths[0]], baseline)
    verify_lua_metadata(baseline['android3060/' + ROWS[0][2] + '.ab'])
    verify_delivery(baseline)
    old = plain(ROOT / 'tools/pr3_compat_baseline.lua', 256_000).read_bytes()
    new = plain(ROOT / 'tools/pr3_compat_3060.lua', 256_000).read_bytes()
    need(old.replace(b'\r\n', b'\n') != new.replace(b'\r\n', b'\n'), 'Lua source has no byte difference')
    print(f'PR3_SOURCE_DIFF_OK old={len(old)} new={len(new)} sha256={meta(new)["sha256"]}')


if __name__ == '__main__':
    main()
