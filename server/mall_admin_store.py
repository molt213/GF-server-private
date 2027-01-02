"""商城目录、常规报价与管理页存储。

安全约束：
  · 不接收任何来自请求的文件名/路径；所有落盘目标都由本文件的 _BASE
    （gfserver.py 所在目录）拼出，且文件名是字面量。
  · 写操作用固定临时文件 + Path.replace 原子替换。
"""
import functools
import json
import os
import re
import shutil
import threading
import time
from fractions import Fraction
from pathlib import Path

_BASE = os.path.dirname(os.path.abspath(__file__))

_ADMIN_LOCK = threading.Lock()

_SNAPSHOT_DIR = Path(_BASE, "data", "stc", "snapshots")
_SNAPSHOT_KEEP = 20
_SNAPSHOT_NAME_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-z0-9_]+[.]json$")


def admin_lock():
    return _ADMIN_LOCK


@functools.lru_cache(maxsize=1)
def extension():
    """补充目录随服务包更新，进程内只读。旧安装没有补充表时保留原货架。"""
    path = Path(_BASE, "data", "stc", "mall_extension.json")
    if not path.is_file():
        return {}
    return json.loads(path.read_bytes())


def policy(row):
    return extension().get("rules", {}).get(str(row.get("id")), {})


def fixed_reason(row):
    if str(row.get("id")) in ("98007", "98008", "98009"):
        return "有效期内限购一次"
    if (policy(row).get("once") or str(row.get("type")) in ("66", "88")
            or str(row.get("skin") or "0") != "0"):
        return "一次性解锁"
    return ""


def limit_row(row, override=None):
    item = dict(row)
    item.pop("_origin", None)
    # 兼容旧管理页的回显与同型包优先级。保留原表字段，不把手填值写成购买门槛。
    if override is not None and not fixed_reason(item):
        if type(override) is not int or not 1 <= override <= 999:
            raise ValueError("限购次数应为 1 至 999 的整数")
        item["_mall_limit"] = override
    return item


def deal_folds(deals, preferred=()):
    """返回隐藏主号 → 同组保留主号。仅在本次选择内比较，不自动上架未选项。"""
    groups = {}
    for row, amounts in deals:
        if amounts and int(row.get("gemprice") or 0) > 0:
            groups.setdefault(frozenset(amounts), []).append((row, amounts))
    folded = {}
    for keys, group in groups.items():
        if len(group) < 2:
            continue
        # 每个奖励维度的最大单包量记 1 单位，避免把几千资源直接与一张契约相加。
        maxima = {k: max(a[k] for _, a in group) for k in keys}

        def rank(pair):
            row, amounts = pair
            mid = str(row["id"])
            value = sum(Fraction(amounts[k], maxima[k]) for k in keys)
            return (mid in preferred, row.get("_mall_limit") is not None,
                    value / int(row["gemprice"]), value, -int(mid))

        winner = str(max(group, key=rank)[0]["id"])
        for row, _ in group:
            if str(row["id"]) != winner:
                folded[str(row["id"])] = winner
    return folded


def active_rows(rows):
    """仅为打包时已核对的旧货架补货。自选列表、旧快照均按实际选择去重。"""
    data = extension()
    if not data:
        return rows
    keys = [str(r["id"]) for r in rows]
    if keys == data["original"] and rows and not rows[0].get("_mall_saved"):
        return _initial_rows()
    if not any(k in data["aliases"] for k in keys):
        return rows
    selected = {}
    for row in rows:
        mid = str(row["id"])
        key = data["aliases"].get(mid, mid)
        selected[key] = dict(row, id=key)
    return list(selected.values())


@functools.lru_cache(maxsize=1)
def _initial_rows():
    catalog = {r["id"]: r for r in load_catalog()}
    return [limit_row(catalog[mid]) for mid in extension()["initial"]]


def load_mall(default=None):
    try:
        return json.loads(Path(
            _BASE, "data", "stc", "mall_info.json").read_text(
                encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_full(default=None):
    try:
        return json.loads(Path(
            _BASE, "data", "stc", "mall_info_full.json").read_text(
                encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_custom(default=None):
    """自定义商品母表（data/stc/mall_info_custom.json）。"""
    try:
        return json.loads(Path(
            _BASE, "data", "stc", "mall_info_custom.json").read_text(
                encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_catalog():
    """官方全集 + 自定义母表合并，按 id 去重（custom 覆盖同 id）。

    每行副本附加 "_origin"（"official"/"custom"），调用方写回当前表前
    必须把这个临时字段去掉。读失败不抛，返回空 list。
    """
    try:
        full = load_full(None)
        custom = load_custom(None)
        if not isinstance(full, list) or not isinstance(custom, list):
            return []
        rows = []
        positions = {}
        data = extension()
        for origin, source in (("official", full), ("custom", custom),
                               ("custom", data.get("extra", []))):
            for row in source:
                if not isinstance(row, dict):
                    continue
                item = dict(row)
                item["_origin"] = origin
                rid = str(item.get("id") or "")
                if rid in data.get("aliases", {}) or str(item.get("type")) == "9":
                    continue
                if rid and rid in positions:
                    rows[positions[rid]] = item
                else:
                    if rid:
                        positions[rid] = len(rows)
                    rows.append(item)
        return rows
    except Exception:
        return []


def load_labels(default=None):
    try:
        return json.loads(Path(
            _BASE, "data", "stc", "mall_labels.json").read_text(
                encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_auto(default=None):
    """上次保存前的当前表（data/stc/mall_info.auto.bak）。"""
    try:
        return json.loads(Path(
            _BASE, "data", "stc", "mall_info.auto.bak").read_text(
                encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_prev(default=None):
    """上一步操作前的当前表（data/stc/mall_info.prev.bak）。"""
    try:
        return json.loads(Path(
            _BASE, "data", "stc", "mall_info.prev.bak").read_text(
                encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_mall(rows):
    """原子替换 data/stc/mall_info.json。"""
    text = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    Path(_BASE, "data", "stc", "mall_info.admin.tmp").write_text(
        text, encoding="utf-8")
    Path(_BASE, "data", "stc", "mall_info.admin.tmp").replace(
        Path(_BASE, "data", "stc", "mall_info.json"))


def write_custom(rows):
    """原子替换 data/stc/mall_info_custom.json。"""
    text = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    tmp = Path(_BASE, "data", "stc", "mall_info_custom.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(Path(_BASE, "data", "stc", "mall_info_custom.json"))


def _atomic_copy(src, dst):
    """原子复制：先写 dst + .tmp，再 os.replace 落盘；失败时清掉 tmp。"""
    src = Path(src)
    dst = Path(dst)
    tmp = Path(str(dst) + ".tmp")
    try:
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def snapshot(tag):
    """当前表 → data/stc/snapshots/<yyyyMMdd-HHmmss>-<tag>.json。

    快照就是撤销历史栈；写完后按文件名排序只保留最近 _SNAPSHOT_KEEP 份。
    """
    if not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z0-9_]+", tag):
        raise ValueError("snapshot tag 只能包含字母数字下划线")
    _SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    name = "%s-%s.json" % (time.strftime("%Y%m%d-%H%M%S"), tag)
    dst = _SNAPSHOT_DIR / name
    _atomic_copy(Path(_BASE, "data", "stc", "mall_info.json"), dst)
    files = sorted(p for p in _SNAPSHOT_DIR.glob("*.json") if p.is_file())
    for old in files[:-_SNAPSHOT_KEEP]:
        try:
            old.unlink()
        except OSError:
            pass
    return dst


def list_snapshots():
    """快照清单（按文件名倒序，最新的在前）。"""
    out = []
    try:
        paths = [p for p in _SNAPSHOT_DIR.glob("*.json") if p.is_file()]
    except OSError:
        return out
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows = len(data) if isinstance(data, list) else 0
        except (OSError, ValueError):
            rows = 0
        out.append({"name": path.name, "bytes": stat.st_size,
                    "mtime": int(stat.st_mtime), "rows": rows})
    out.sort(key=lambda item: item["name"], reverse=True)
    return out


def load_snapshot(name):
    """按名字读取快照；名字不合法或文件不在 snapshots 目录返回 None。"""
    if not isinstance(name, str) or not _SNAPSHOT_NAME_RE.fullmatch(name):
        return None
    path = _SNAPSHOT_DIR / name
    try:
        if path.parent.resolve() != _SNAPSHOT_DIR.resolve():
            return None
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def delete_snapshot(name):
    """删除一个快照（名字规则与 load_snapshot 相同）。"""
    if not isinstance(name, str) or not _SNAPSHOT_NAME_RE.fullmatch(name):
        return False
    try:
        (_SNAPSHOT_DIR / name).unlink()
        return True
    except OSError:
        return False


def backup_auto():
    """当前表 → data/stc/mall_info.auto.bak。"""
    _atomic_copy(Path(_BASE, "data", "stc", "mall_info.json"),
                 Path(_BASE, "data", "stc", "mall_info.auto.bak"))


def backup_before_restore():
    """当前表 → data/stc/mall_info.before_restore.bak。"""
    _atomic_copy(Path(_BASE, "data", "stc", "mall_info.json"),
                 Path(_BASE, "data", "stc", "mall_info.before_restore.bak"))


def backup_prev():
    """上一步操作前的当前表 → data/stc/mall_info.prev.bak。"""
    _atomic_copy(Path(_BASE, "data", "stc", "mall_info.json"),
                 Path(_BASE, "data", "stc", "mall_info.prev.bak"))
