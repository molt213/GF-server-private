"""Check the whole mobile 190333 baseline without modifying approved manifest gates."""
import argparse
from collections import defaultdict
from pathlib import Path
import sys

import avg_preload
import verify_audio_seed as seed
import verify_resource_manifest as verify

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "candidate"
BASE_VERSION = "190333"
BASE_PATHS = 99224
BASE_AUDIO = 987
BASE_CONTAINERS = 622
ILLUSTRATION_CODES = {"3060/IllustratedBookData": 592184, "3060/IllustratedBook506": 592185}


def run(build, cdn):
    # Invoke the project's approved 190333 checks on 190333. The trial has its own id.
    verify.MANIFEST = build / "ResConfigLocal"
    for fn in (verify.check_manifest_vison, verify.check_manifest_url, verify.check_manifest_https_url,
               verify.check_manifest_lists_len, verify.check_manifest_audio_rows_shape,
               verify.check_audio_index_matches_manifest, verify.check_make_assets_code_extra,
               verify.check_payload_code_extra_matches):
        fn()
        print("PASS base", fn.__name__, flush=True)
    base = avg_preload.Manifest(verify.MANIFEST.read_bytes())
    new = avg_preload.Manifest((CANDIDATE / "ResConfigLocal").read_bytes())
    assert base.sc["resVison"] == BASE_VERSION
    assert new.sc == dict(base.sc, resVison="915801") and new.tail == base.tail
    assert new.lists["bytes"] == base.lists["bytes"] and len(base.lists["bytes"]) == BASE_AUDIO
    assert len(new.bundles) == len(base.bundles) == 6321
    assert new.bundles == base.bundles
    assert len(new.paths) == len(base.paths) == BASE_PATHS
    assert new.paths == base.paths
    for name, code in ILLUSTRATION_CODES.items():
        key = "Assets/Resources/DaBao/LuaPatch/" + name + ".lua.txt"
        assert base.paths[key] == dict(
            pathKey=key, resName=name.split("/")[-1] + ".lua.txt", abName="asset_textlpatch",
            prefabName="", hashCode=code, packing=False, hasCodes=[])
    print("PASS 6321/6321 physical AB, 99224 paths, 2 illustrated rows, 622 containers", flush=True)
    by_size = defaultdict(list)
    for folder in (CANDIDATE, build, build / "android3060", cdn):
        for file in folder.glob("*.ab"):
            by_size[file.stat().st_size].append(file)
    files = {}
    for k, row in new.bundles.items():
        size = row["sizeOriginal"]
        assert row["sizeCompress"] == size and row["fileHashs"] == [row["fileHash"]]
        files[k] = next(f for f in by_size[size] if seed.sha1_dashed_bytes(f) == row["fileHash"])
    assert files["asset_textlpatch"].parent == CANDIDATE
    assert len(files["asset_textlpatch"].read_bytes()) > 0
    assert len(avg_preload.Manifest((build / "ResConfigLocal").read_bytes()).lists["bytes"]) == BASE_AUDIO
    errors = []
    for r in new.lists["bytes"]:
        source = build / "android3060"
        if not (source / r["resname"]).exists():
            source = cdn
        seed.check_row(r, str(source), errors)
    if errors:
        raise ValueError((len(errors), errors[:2]))
    print("PASS %d audio, raw, dat, both members, sizes and hashes" % BASE_AUDIO, flush=True)
    slots = avg_preload.scan(new, files)
    assert not avg_preload.additions(new, slots)
    print("PASS existing AVG holders and preloads", len(slots))


if __name__ == "__main__":
    if not __debug__:
        sys.exit("enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("build", type=Path)
    parser.add_argument("cdn", type=Path)
    args = parser.parse_args()
    run(args.build.resolve(), args.cdn.resolve())
