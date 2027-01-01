"""Read-only adjacent audio migration audit. Print a snapshot or compare two snapshots.

python -IB tools/compare_audio_patch.py history
python -IB tools/compare_audio_patch.py snapshot MANIFEST BUNDLE [--archive]
python -IB tools/compare_audio_patch.py compare PREVIOUS.json CURRENT.json

Keep stdout in the authorized release archive, not in the APK. A digest does not
establish provenance; generate each snapshot from its own original files.
"""
import argparse
import ast
import subprocess
import hashlib
import json
from pathlib import Path
import sys

AUDIO = 'assets/resources/dabao/luapatch/3060/commonaudiocontroller.lua.txt'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def history():
    """Read committed metadata as data only. Never import or run historical code."""
    root = Path(__file__).resolve().parents[1]
    def read(ref, name):
        if ref is None:
            return (root / name).read_bytes()
        return subprocess.check_output(['git', 'show', ref + ':' + name], cwd=root)

    indexes = []
    seeds = []
    for ref in ('08b95c9', '41085da', None):
        seed = json.loads(read(ref, 'tools/audio_seed_rows.json'))
        tree = ast.parse(read(ref, 'server/audio_index.py'))
        rows = ast.literal_eval(next(n.value for n in tree.body if isinstance(n, ast.Assign)
                                    and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'AUDIO_ROWS'))
        expected = {r['resname']: (r['fileName'], r['sizeOriginal'], r['fileHash']) for r in seed}
        if len(expected) != len(seed) or expected != {k: v[:3] for k, v in rows.items()}:
            raise ValueError(f'{ref}: seed/index mismatch')
        if ref is not None and len(seed) != 986:
            raise ValueError(f'{ref}: seed/index mismatch')
        if ref is None and len(seed) != 987:
            raise ValueError(f'{ref}: seed/index mismatch')
        indexes.append(rows)
        seeds.append(seed)
    old, new, current = indexes
    if (not seeds[0] == seeds[1] or seeds[2][:986] != seeds[0]
            or any(current.get(k) != v for k, v in new.items())):
        raise ValueError('seed or current index drift')
    sys.path.insert(0, str(root / 'tools'))
    import verify_resource_manifest as verify
    live = {r['resname']: (r['fileName'], r['sizeOriginal'], r['fileHash'],
                           r['fileHashs'][0], r['sizeCompress']) for r in verify._audio_rows()}
    if live != current:
        raise ValueError('live manifest/index mismatch')
    print('08b95c9 -> 41085da: 986 identical seed identities; current has %d rows '
          'with the same 986-row prefix and matches manifest' % len(seeds[2]))
    print('changed dat_sha1, dat_size:', [sum(old[k][i] != new[k][i] for k in old) for i in (3, 4)])


def snapshot(manifest, bundle):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import patch_active_lua as patch
    raw = patch.find_resdata(patch.UnityPy.load(str(manifest))).get_raw_data()
    header, sc, lists, enc, tail = patch.tm.parse(raw)
    _, row = patch.find_manifest_entry(lists)
    size = bundle.stat().st_size
    sha = patch.sha1_dashed_file(str(bundle))
    if (row['fileHash'] != sha or row['fileHashs'] != [sha] or row['crc'] != 0
            or row['sizeOriginal'] != size or row['sizeCompress'] != size
            or len(lists['bytes']) != 987 or not 0 < tail < len(raw)
            or patch.tm.serialize(header, sc, lists, enc) != raw[:tail]):
        raise ValueError('manifest does not match bundle or failed round trip')
    version = int(sc['resVison'])
    # Mask only the version and the fields verified against the bundle above.
    sc['resVison'] = '000000'
    row.update(fileHash='00-' * 19 + '00', fileHashs=['00-' * 19 + '00'],
               sizeOriginal=0, sizeCompress=0)
    env = patch.UnityPy.load(str(bundle))
    mapping = patch.find_container_map(env)
    assets = patch.snapshot_text_assets(env)
    target = mapping[AUDIO]
    if len(assets) != 622 or target not in assets:
        raise ValueError('unexpected TextAsset layout')
    return dict(version=version, manifest=digest(manifest.read_bytes()),
                bundle=digest(bundle.read_bytes()), size=size,
                fixed_manifest=digest(patch.tm.serialize(header, sc, lists, enc)),
                tail=digest(raw[tail:]), audio=digest(json.dumps(lists['bytes'], sort_keys=True).encode()),
                mapping=digest(json.dumps(mapping, sort_keys=True).encode()), target=str(target),
                assets={str(pid): list(values) for pid, values in assets.items()})


def compare(before, after):
    if after['version'] != before['version'] + 1:
        raise ValueError('not adjacent versions')
    for field in ('fixed_manifest', 'tail', 'audio', 'mapping', 'target'):
        if before[field] != after[field]:
            raise ValueError('unexpected change: ' + field)
    for field in ('manifest', 'bundle'):
        if before[field] == after[field]:
            raise ValueError('unchanged: ' + field)
    a, b = before['assets'], after['assets']
    target = before['target']
    if len(a) != 622 or a.keys() != b.keys() or target not in a or a[target][0] != b[target][0]:
        raise ValueError('TextAsset layout changed')
    if {k for k in a if a[k] != b[k]} != {target} or a[target][1] == b[target][1]:
        raise ValueError('expected only CommonAudioController content to change')
    return f"{before['version']} -> {after['version']}: only CommonAudioController changed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('history')
    for name in ('snapshot', 'compare'):
        command = actions.add_parser(name)
        command.add_argument('left', type=Path)
        command.add_argument('right', type=Path)
        if name == 'snapshot':
            command.add_argument('--archive', action='store_true',
                                 help='Create a new docs/audio-patch-VERSION.json (never overwrite)')
    args = parser.parse_args()
    if args.action == 'history':
        return history()
    for path in (args.left, args.right):
        if not path.is_file():
            parser.error(f'cannot verify: missing {path}')
    if args.action == 'snapshot':
        if args.archive:
            docs = Path(__file__).resolve().parents[1] / 'docs'
            for path in (args.left, args.right, docs):
                if path.absolute() != path.resolve(strict=True) or path.is_symlink():
                    parser.error('archive requires unlinked paths')
            data = snapshot(args.left, args.right)
            # Expose only numeric IDs, digests and lengths, not embedded names.
            for entry in data['assets'].values():
                entry[0] = digest(entry[0].encode('utf-8'))
            dest = docs / f"audio-patch-{data['version']}.json"
            if dest.is_symlink() or dest.exists():
                parser.error('archive already exists')
            with dest.open('x', encoding='utf-8', newline='\n') as out:
                json.dump(data, out, sort_keys=True, indent=1)
                out.write('\n')
            print(dest.name)
        else:
            print(json.dumps(snapshot(args.left, args.right), sort_keys=True))
    else:
        print(compare(*(json.loads(path.read_text('utf-8-sig')) for path in (args.left, args.right))))


if __name__ == '__main__':
    main()
