"""Delete round-14 verification screenshots, keeping the acceptance evidence.

Retention rule (same as docs/screenshot_cleanup_manifest_r14.txt):
  docs/shots_r14/prep_main.png
  docs/shots_r14/round1_i*.png

Everything else in these locations is a throwaway capture:
  docs/shots_r14/*.png (not retained above)
  docs/shots_r13/*.png
  server/_s*.png
  server/logs/_final_client*.png

Dry run by default; pass --apply to delete. Writes the deleted-path list to
docs/screenshot_cleanup_manifest_r14.txt.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS_R14 = ROOT / "docs" / "shots_r14"
SHOTS_R13 = ROOT / "docs" / "shots_r13"
SERVER_DIR = ROOT / "server"
SERVER_LOGS = ROOT / "server" / "logs"
MANIFEST = ROOT / "docs" / "screenshot_cleanup_manifest_r14.txt"

KEEP_NAMES = {"prep_main.png"}


def _png(name: str) -> bool:
    return name.lower().endswith(".png")


def _retained_r14(name: str) -> bool:
    if name in KEEP_NAMES:
        return True
    return name.startswith("round1_i") and _png(name)


def collect() -> list[Path]:
    targets: list[Path] = []
    if SHOTS_R14.is_dir():
        for name in sorted(os.listdir(SHOTS_R14)):
            path = SHOTS_R14 / name
            if path.is_file() and _png(name) and not _retained_r14(name):
                targets.append(path)
    if SHOTS_R13.is_dir():
        for name in sorted(os.listdir(SHOTS_R13)):
            path = SHOTS_R13 / name
            if path.is_file() and _png(name):
                targets.append(path)
    if SERVER_DIR.is_dir():
        for name in sorted(os.listdir(SERVER_DIR)):
            path = SERVER_DIR / name
            if path.is_file() and name.startswith("_s") and _png(name):
                targets.append(path)
    if SERVER_LOGS.is_dir():
        for name in sorted(os.listdir(SERVER_LOGS)):
            path = SERVER_LOGS / name
            if path.is_file() and name.startswith("_final_client") and _png(name):
                targets.append(path)
    return targets


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="actually delete (default: dry run)")
    args = parser.parse_args()

    targets = collect()
    deleted = 0
    freed = 0
    if args.apply:
        for path in targets:
            try:
                freed += path.stat().st_size
                path.unlink()
                deleted += 1
            except OSError:
                continue
        MANIFEST.write_text(
            "\n".join(
                ["# r14 screenshot cleanup manifest (keep prep_main.png, round1_i*.png)"]
                + [str(p.relative_to(ROOT)).replace("\\", "/") for p in targets]
            )
            + "\n",
            encoding="utf-8",
        )

    kept = 0
    if SHOTS_R14.is_dir():
        kept = sum(1 for name in os.listdir(SHOTS_R14) if _png(name))
    mode = "apply" if args.apply else "dry"
    print(f"CLEANUP mode={mode} deleted={deleted} freed={freed} kept={kept} candidates={len(targets)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
