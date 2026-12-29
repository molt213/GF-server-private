"""Publish activity settings and STC as one generation (single local writer).

The only commit point is HEAD. ZIPs are immutable, content-addressed and fsynced
before HEAD is published. The last complete generation is carried in HEAD so a
bad current ZIP/record never pairs with the previous configuration or version.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from functools import lru_cache


VERSION = re.compile(r"[0-9a-f]{32}")
DIGEST = re.compile(r"[0-9a-f]{64}")
DIRECTORY = ".event-stc"


def _json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _sync_dir(path):
    if os.name == "nt":
        # Windows publishes renames with write-through instead (see _replace).
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace(src, dst):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        fn = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        fn.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        fn.restype = wintypes.BOOL
        if not fn(os.fspath(src), os.fspath(dst), 0x1 | 0x8):  # REPLACE_EXISTING | WRITE_THROUGH
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.replace(src, dst)


def _publish(stage, target):
    # Flush file contents before making the name visible, then persist the rename.
    with stage.open("rb+") as f:
        os.fsync(f.fileno())
    _replace(stage, target)
    _sync_dir(target.parent)


def _digest_file(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _file_id(path):
    # On Windows fstat includes volume/file IDs that path.stat may omit.
    with path.open("rb") as f:
        return _identity(os.fstat(f.fileno()))


@lru_cache(maxsize=8)
def _checked_digest(path, identity):
    with path.open("rb") as f:
        if _identity(os.fstat(f.fileno())) != identity:
            raise OSError("STC ZIP changed before validation")
        digest = hashlib.file_digest(f, "sha256").hexdigest()
        if _identity(os.fstat(f.fileno())) != identity:
            raise OSError("STC ZIP changed during validation")
    return digest


class Store:
    def __init__(self, data_dir):
        self.root = Path(data_dir) / DIRECTORY
        self.head = self.root / "head.json"

    def start(self):
        self.root.mkdir(exist_ok=True)
        _sync_dir(self.root.parent)
        return self.root / "build.tmp"

    def _zip(self, digest):
        return self.root / (digest + ".zip")

    def _verify(self, record):
        if not isinstance(record, dict):
            raise ValueError("invalid STC record")
        version, digest = record.get("version"), record.get("zip_sha256")
        if not (isinstance(version, str) and VERSION.fullmatch(version)
                and isinstance(digest, str) and DIGEST.fullmatch(digest)
                and isinstance(record.get("state"), dict)):
            raise ValueError("invalid STC generation fields")
        payload = {key: record[key] for key in ("version", "zip_sha256", "state")}
        if record.get("seal") != hashlib.sha256(_json_bytes(payload)).hexdigest():
            raise ValueError("STC generation settings/version seal mismatch")
        path = self._zip(digest)
        if _checked_digest(path, _file_id(path)) != digest:
            raise ValueError("STC ZIP SHA-256 mismatch")
        return record, path

    def _head(self):
        try:
            with self.head.open("rb") as f:
                obj = json.load(f)
        except FileNotFoundError:
            return None
        except ValueError as exc:
            raise OSError("invalid STC commit record") from exc
        if not isinstance(obj, dict) or obj.get("format") != 1:
            raise OSError("unknown STC commit record format")
        return obj

    def resolve(self, version=None):
        head = self._head()
        if head is None:
            return None
        for slot in ("current", "previous", "previous_download"):
            if slot == "previous_download" and version is None:
                break  # never activate historical cache-only settings
            record = head.get(slot)
            if version is not None and (not isinstance(record, dict) or record.get("version") != version):
                continue
            try:
                return self._verify(record)
            except (OSError, ValueError):
                continue
        if version is None:
            raise OSError("neither of the last two STC generations is complete")
        return None

    def snapshot(self, source, settings, *, version=None):
        """Persist candidate bytes without publishing any active setting or version."""
        build = self.start()
        source = Path(source)
        digest = _digest_file(source)
        version = version or digest[:32]
        target = self._zip(digest)
        stage = self.root / "zip.tmp"
        if not target.is_file() or _checked_digest(target, _file_id(target)) != digest:
            if source == build:
                stage = build
            else:
                shutil.copyfile(source, stage)
                if _digest_file(stage) != digest:
                    raise OSError("STC source changed while making generation snapshot")
            _publish(stage, target)
        record = {"version": version, "zip_sha256": digest, "state": settings}
        record["seal"] = hashlib.sha256(_json_bytes(record)).hexdigest()
        self._verify(record)
        return record

    def commit(self, source, settings, *, version=None, previous=None):
        record = self.snapshot(source, settings, version=version)
        version = record["version"]
        if previous is not None and previous["version"] == version and previous["zip_sha256"] != record["zip_sha256"]:
            raise OSError("refusing to reuse an STC cache key for different bytes")
        head = self._head()
        if head is not None:
            # Don't replace a surviving record with a different ZIP under its key.
            for slot in ("current", "previous", "previous_download"):
                old = head.get(slot)
                if isinstance(old, dict) and old.get("version") == version and old.get("zip_sha256") != record["zip_sha256"]:
                    raise OSError("refusing to reuse an STC cache key for different bytes")
        if head is not None and head.get("current") == record:
            return record
        previous_download = None
        if head is not None and previous is not None:
            # A settings-only update still rolls back to the immediately prior
            # settings. Keep one distinct older ZIP even when both rollback slots
            # share bytes, so in-flight requests can survive one more save.
            for slot in ("current", "previous", "previous_download"):
                older = head.get(slot)
                if isinstance(older, dict) and older.get("version") not in (version, previous["version"]):
                    try:
                        previous_download, _ = self._verify(older)
                        break
                    except (ValueError, OSError):
                        continue
        head_stage = self.root / "head.tmp"
        head_stage.write_bytes(_json_bytes({"format": 1, "current": record, "previous": previous,
                                            "previous_download": previous_download}))
        _publish(head_stage, self.head)
        # After the durable commit, unreferenced ZIPs are no longer needed. On a
        # failed unlink (e.g. a reader still has it open on Windows), try next save.
        retained = {item["zip_sha256"] for item in (record, previous, previous_download) if item is not None}
        try:
            for path in self.root.iterdir():
                if path.suffix == ".zip" and DIGEST.fullmatch(path.stem) and path.stem not in retained:
                    try:
                        path.unlink()
                    except OSError:
                        pass
        except OSError:
            pass  # The durable commit already succeeded; GC is not publication.
        return record
