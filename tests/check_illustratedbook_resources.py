"""Check the whole mobile overlay without modifying any approved manifest gates."""
import argparse
from collections import defaultdict
from pathlib import Path
import sys

import avg_preload
import verify_audio_seed as seed
import verify_resource_manifest as verify

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "candidate"


def run(build, cdn):
    # Invoke the project's approved 190325 checks on 190325. The trial has its own id.
    verify.MANIFEST = build / "ResConfigLocal"
    for fn in (verify.check_manifest_vison, verify.check_manifest_url, verify.check_manifest_https_url,
               verify.check_manifest_lists_len, verify.check_manifest_audio_rows_shape,
               verify.check_audio_index_matches_manifest, verify.check_make_assets_code_extra,
               verify.check_payload_code_extra_matches):
        fn()
        print("PASS base", fn.__name__, flush=True)
    base = avg_preload.Manifest(verify.MANIFEST.read_bytes())
    new = avg_preload.Manifest((CANDIDATE / "ResConfigLocal").read_bytes())
    assert new.sc == dict(base.sc, resVison="915801") and new.tail == base.tail
    assert new.lists["bytes"] == base.lists["bytes"]
    assert len(new.bundles) == len(base.bundles) == 6321
    assert {k for k in new.bundles if new.bundles[k] != base.bundles[k]} == {"asset_textlpatch"}
    assert len(new.paths) == len(base.paths)+2
    assert all(new.paths[k] == v for k,v in base.paths.items())
    added = set(new.paths)-set(base.paths)
    assert {new.paths[k]["resName"] for k in added} == {
        "IllustratedBookData.lua.txt", "IllustratedBook506.lua.txt"}
    assert all(not new.paths[k]["hasCodes"] for k in added)
    by_size = defaultdict(list)
    for folder in (CANDIDATE, build, build/"android3060", cdn):
        for file in folder.glob("*.ab"):
            by_size[file.stat().st_size].append(file)
    files = {}
    for k,row in new.bundles.items():
        size = row["sizeOriginal"]
        assert row["sizeCompress"] == size and row["fileHashs"] == [row["fileHash"]]
        files[k] = next(f for f in by_size[size] if seed.sha1_dashed_bytes(f) == row["fileHash"])
    assert files["asset_textlpatch"].parent == CANDIDATE
    print("PASS 6321/6321 physical AB, hasCodes preserved, new paths",len(added),flush=True)
    errors = []
    for r in new.lists["bytes"]:
        source = build / "android3060"
        if not (source / r["resname"]).exists():
            source = cdn
        seed.check_row(r, str(source), errors)
    if errors:
        raise ValueError((len(errors), errors[:2]))
    print("PASS 989 audio, raw, dat, both members, sizes and hashes",flush=True)
    slots = avg_preload.scan(new, files)
    assert not avg_preload.additions(new, slots)
    print("PASS existing AVG holders and preloads",len(slots))


if __name__ == "__main__":
    if not __debug__:
        sys.exit("enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("build", type=Path)
    parser.add_argument("cdn", type=Path)
    args = parser.parse_args()
    run(args.build.resolve(), args.cdn.resolve())
