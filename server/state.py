"""M4: L1 player-state layer -- atomic rewrite + change log.

handlers.py reads content/player/l1.json through its own mtime cache; writes
(建造/后勤/抽奖/购买/领奖…) go through here so every mutation is persisted
atomically and every change is logged with a timestamp.

The three paths are fixed literals (this is a single-user local research
server); pathlib is used for the write so no derived path is ever joined.
"""
import calendar
import json
import math
import os
import sys
import threading
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
L1_FILE = _HERE / "content" / "player" / "l1.json"
L1_TMP = _HERE / "content" / "player" / "l1.json.tmp"
L1_LOG = _HERE / "content" / "player" / "l1.changes.log"


def _runtime_path(path):
    """Keep the production path unless an offline test binds its own paths before import."""
    return path


_lock = threading.RLock()


# ---------------------------------------------------------------- 测试时钟
# GF_CLIENT_NOW（默认关闭）：把服务端「当前时间」整体平移到指定时刻，并继续
# 走秒（客户端 GetCurrentTimeStamp = loginServerTime + 本地已过秒数，冻结值
# 会让客户端越走越超前）。值支持 epoch 秒（如 1795406400）或北京时间串
# "2026-11-23 12:00:00"（与 gfserver version 的 now / handlers._bp_epoch 同
# 口径）。未设置或解析失败时**完全**走真实时间——正式启动不要设置。
# 环境变量在每次取时读取（而不是 import 时缓存），这样同一进程内也能开/关，
# 便于只读验收器断言「默认关闭 / 设置后生效」；默认路径行为不变。
_CLOCK_LOCK = threading.Lock()
_CLOCK = {"raw": None, "fake": None, "real": None}


def _parse_fake_base(raw):
    """GF_CLIENT_NOW → epoch 秒；坏值回 None。"""
    if raw.isdigit():
        return int(raw)
    try:
        # strptime 按 UTC 解，再减 8h → 北京时间串对应的 epoch。
        return calendar.timegm(
            time.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")) - 8 * 3600
    except (ValueError, OverflowError):
        return None


def _clock():
    """返回 (fake_base, real_base)；fake_base=None 表示走真实时间。"""
    raw = (os.environ.get("GF_CLIENT_NOW") or "").strip()
    with _CLOCK_LOCK:
        if raw != _CLOCK["raw"]:
            fake = _parse_fake_base(raw) if raw else None
            if raw and fake is None:
                print("!! GF_CLIENT_NOW 无法解析: %r（按真实时间运行）" % raw,
                      file=sys.stderr)
            _CLOCK["raw"] = raw
            _CLOCK["fake"] = fake
            _CLOCK["real"] = time.time() if fake is not None else None
        return _CLOCK["fake"], _CLOCK["real"]


def now():
    fake, real = _clock()
    if fake is None:
        return int(time.time())
    return int(fake + (time.time() - real))


def load():
    with _lock:
        return json.loads(L1_FILE.read_text(encoding="utf-8"))


class CommittedAuditError(OSError):
    """L1 已替换成功，只有变更日志的追加失败；不得重放这次事务。"""


def save(d, note=""):
    with _lock:
        L1_TMP.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        L1_TMP.replace(L1_FILE)
        try:
            with L1_LOG.open("a", encoding="utf-8") as f:
                f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), note))
        except OSError as exc:
            raise CommittedAuditError(str(exc)) from exc


def mutate(fn, note=""):
    """Apply fn(l1) -> result, persist, return result."""
    with _lock:
        d = load()
        result = fn(d)
        save(d, note)
        return result


def mutate_if(validate, fn, note=""):
    """Validate and apply on the same locked snapshot; rejected checks never write.

    validate must be read-only. Returns (accepted, result), without inferring
    whether to save from the application function's return value. On an audit-only
    failure, CommittedAuditError.result carries the same accepted result.
    """
    class Rejected(Exception):
        pass

    completed = False
    result = None

    def apply(d):
        nonlocal completed, result
        if not validate(d):
            raise Rejected
        result = fn(d)
        completed = True
        return result

    try:
        return True, mutate(apply, note)
    except Rejected:
        return False, None
    except CommittedAuditError as exc:
        if completed:
            # The callback finished on the locked snapshot that was replaced.
            # Preserve its result without rereading or retrying the transaction.
            exc.result = (True, result)
        raise


def report_post_commit(note, exc):
    try:
        print('!! %s 已提交，日志写入失败：%s' % (note, exc), file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass  # 诊断流也不可用时不推翻已换盘的结果。


def confirmed_mutate_if(validate, fn, note):
    """仅用于 L1 换盘即成交的入口；保留提交前异常和业务拒绝。"""
    try:
        return mutate_if(validate, fn, note)
    except CommittedAuditError as exc:
        if not hasattr(exc, 'result'):
            raise
        report_post_commit(note, exc)
        return exc.result


def confirmed_mutate(fn, note):
    return confirmed_mutate_if(lambda d: True, fn, note)[1]


def post_commit_note(note):
    try:
        log_note(note)
    except OSError as exc:
        report_post_commit('补充记录', exc)


def log_note(note):
    """补充一条变更日志（mutate 之后才拿得到结果的场合）。"""
    with _lock:
        with L1_LOG.open("a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), note))


# ------------------------------------------------------------------ helpers

def ui(d):
    """取 user_info dict；非 dict 坏档（None/标量/list）归一为 {} 并留痕。

    2026-12-22 复核：旧实现 setdefault("user_info", {}) 在键已存在但值为
    None/'x'/5/[]/True 时原样返回坏值，之后 .get(...) 抛 AttributeError
    → HTTP 500（锚定/月卡/协议/商城等依赖 user_info 的路径）。
    """
    u = d.get("user_info")
    if isinstance(u, dict):
        return u
    if isinstance(d, dict) and "user_info" in d:
        log_note("user_info=%s 坏档已归一为 dict" % type(u).__name__)
    u = {}
    if isinstance(d, dict):
        d["user_info"] = u
    return u


def _int_or_zero(value):
    """L1 数值字段安全转 int（None/坏串/Infinity/超长数字都回 0）。"""
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def add_res(d, **kv):
    """加减资源（gem/core/coin1..3 都是字符串字段）。只写 user_info——
    四基础资源请用 add_wallet（客户端顶栏钱包锚是 explore_info）。"""
    u = ui(d)
    for k, v in kv.items():
        cur = _int_or_zero(u.get(k))
        u[k] = str(cur + _int_or_zero(v))


def explore_info(d, create=True):
    """取 explore_info dict；非 dict 坏档（None/标量/list）归一为 {} 并留痕。

    2026-12-22 复核：add_wallet/sync_wallet 旧实现 setdefault 后直接 .get，
    键已存在但值为 'x'/5/True/3.5/[1] 时抛 AttributeError → HTTP 500
    （锚定构筑/月卡 card2/quickBuy 等所有写钱包路径）。缺失键仍按旧行为
    静默创建，只有「键存在但类型不对」才记录日志；create=False 供只读
    预检（如 factory._wallet_num）使用，不往 d 里写新键。
    """
    ex = d.get("explore_info") if isinstance(d, dict) else None
    if isinstance(ex, dict):
        return ex
    if isinstance(d, dict) and "explore_info" in d:
        log_note("explore_info=%s 坏档已归一为 dict" % type(ex).__name__)
    ex = {}
    if create and isinstance(d, dict):
        d["explore_info"] = ex
    return ex


# 四基础资源：客户端顶栏/扣款钱包从 explore_info 重建（GameData::ReadUserInfo
# 末尾 DecodeExploreBalance 覆盖 user_info 初值，2026-10-06 实机对账实证：
# 顶栏显示值 == explore_info，与 user_info 无关）。
WALLET_KEYS = ("mp", "ammo", "mre", "part")


def sync_wallet(d):
    """一次性对齐钱包：以 explore_info 为准写回 user_info（无 explore 键时
    反向补种）。丢弃 user_info 里的历史幽灵入账，避免切换后钱包凭空跳涨。
    幂等；之后所有加减必须走 add_wallet 保持两块一致。"""
    ex = explore_info(d)
    u = ui(d)
    for k in WALLET_KEYS:
        if ex.get(k) is not None:
            u[k] = str(ex[k])
        elif u.get(k) is not None:
            ex[k] = str(u[k])


def add_wallet(d, **kv):
    """四基础资源（mp/ammo/mre/part）加减，同时写 user_info 与 explore_info；
    其余键（gem/core/coin…）只落 user_info。前提：两块已 sync_wallet 对齐。"""
    u = ui(d)
    ex = explore_info(d)
    for k, v in kv.items():
        delta = _int_or_zero(v)
        ub = _int_or_zero(u.get(k))
        u[k] = str(ub + delta)
        if k in WALLET_KEYS:
            eb = _int_or_zero(ex.get(k)) if ex.get(k) is not None else ub
            ex[k] = str(eb + delta)


def _next_item_row_id(d, items):
    """为 item_with_user_info 新行分配不冲突的本土 id。

    2026-12-23 复核：旧实现 `str(9000000 + len(items))` 只看行数，不看已有
    行 id。真实 l1.json 已有 id 9000760/9000761（共 762 行，下一新行恰为
    9000762，暂不冲突），但任何增删行导致 len(items) 落到既有 9000xxx id
    上就会撞 id，与 repair_missing_item_ids 的「唯一 id」目标相抵、也让
    客户端 GameData.SetItem 把两行并成一条。改为：从 9000000 起找第一个
    未被任何行占用的数字 id（已占用的字符串 id 一律避开，含坏行里的 id）。
    """
    used = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        raw = it.get("id")
        s = _normalize_item_id(raw.strip() if isinstance(raw, str) else raw)
        if s:
            used.add(s)
    cand = 9000000
    while str(cand) in used:
        cand += 1
    return str(cand)


BP_PT_ITEM = '10606'


def battlepass_points(d, merge=False):
    """同物品的各行按独立余额求和；写时保留首个有效实例及其附加字段。

    返回 (总量, 是否需要归并)。读路径（包括换期快照）不改档。
    """
    rows = d.get('item_with_user_info')
    if not isinstance(rows, (list, dict)):
        return 0, False
    items = list(rows.values()) if isinstance(rows, dict) else rows
    matches = [i for i, row in enumerate(items) if isinstance(row, dict)
               and _normalize_item_id(row.get('item_id')) == BP_PT_ITEM]
    if not matches:
        return 0, False
    keep = next((i for i in matches if _normalize_item_id(items[i].get('id'))), matches[0])
    total = sum(max(0, _int_or_zero(items[i].get('number'))) for i in matches)
    row = items[keep]
    due = (isinstance(rows, dict) or len(matches) > 1 or row['item_id'] != BP_PT_ITEM
           or str(row.get('number')) != str(total))
    if merge and due:
        row.update(item_id=BP_PT_ITEM, number=str(total))
        discard = set(matches) - {keep}
        items[:] = [item for i, item in enumerate(items) if i not in discard]
        d['item_with_user_info'] = items
    return total, due


def sync_battlepass_pt_item(d):
    """把协议兼容镜像与道具真源对齐，缺道具也缺镜像时不凭空加键。"""
    total, _ = battlepass_points(d, merge=True)
    pt = d.get("battlepass_pt_item")
    if not isinstance(pt, dict):
        if total <= 0:
            return total
        pt = d["battlepass_pt_item"] = {}
    if "10606" in pt or total > 0:
        if str(pt.get("10606")) != str(total):
            pt["10606"] = str(total)
    return total


def add_item(d, item_id, num, *, source="item_ids"):
    """道具增减；缺行仅在增量为正时创建。坏行跳过，坏数量归零并留痕。

    新行 id 不与已占用的 id 冲突。协议积分奖在调用方同一事务中先建立当期
    基数，再增库存并同步兼容镜像；coins 列不触发积分奖的换期初始化。
    """
    items = d.get("item_with_user_info")
    if items is None:
        items = d["item_with_user_info"] = []
    elif not isinstance(items, list):
        if isinstance(items, dict):
            items = [v for v in items.values() if isinstance(v, dict)]
        else:
            items = []
        d["item_with_user_info"] = items
    iid = str(item_id)
    is_bp = _normalize_item_id(item_id) == BP_PT_ITEM
    delta = _int_or_zero(num)
    if is_bp:
        iid = BP_PT_ITEM
        if delta > 0 and source == "item_ids":
            from handlers_impl import shop
            # 同协议视图使用 GF_BP_NOW；快照不能包含即将发放的积分。
            shop._bp_prepare_point_grant(d, delta)
        battlepass_points(d, merge=True)
    for it in items:
        if not isinstance(it, dict):
            continue
        if str(it.get("item_id")) == iid:
            raw = it.get("number")
            cur = _int_or_zero(raw)
            if (raw is not None and str(raw).strip() not in ("", "0")
                    and cur == 0):
                log_note("item_id=%s number=%r 非数字，按 0 处理"
                         % (iid, raw))
            it["number"] = str(cur + delta)
            break
    else:
        if delta <= 0:
            return None
        it = {"id": _next_item_row_id(d, items), "item_id": iid,
              "number": str(delta), "last_recover_time": "0"}
        items.append(it)
    if is_bp:
        sync_battlepass_pt_item(d)
    return it


def rows_list(d, key):
    """取 list 行容器（state.add_item 式坏档归一）。

    · 缺失/None → 建立 []（与 add_item 一致，不额外留痕）；
    · dict → 取其中的 dict 行转 list 并留痕；
    · list → 保留 dict 行、剔除夹杂的非 dict 坏行并留痕；
    · 其它标量/坏值 → 归一为 [] 并留痕。
    """
    if not isinstance(d, dict):
        return []
    cur = d.get(key)
    if cur is None:
        cur = []
        d[key] = cur
        return cur
    if isinstance(cur, list):
        bad = sum(1 for r in cur if not isinstance(r, dict))
        if bad:
            rows = [r for r in cur if isinstance(r, dict)]
            d[key] = rows
            log_note("%s 含 %d 个非 dict 坏行，已剔除以归一为 dict 行 list"
                     % (key, bad))
            return rows
        return cur
    src = cur
    if isinstance(cur, dict):
        rows = [v for v in cur.values() if isinstance(v, dict)]
    else:
        rows = []
    d[key] = rows
    log_note("%s=%s 坏档已归一为 list（%d 行）"
             % (key, type(src).__name__, len(rows)))
    return rows


def add_skin(d, skin_id):
    """皮肤入账（skin_with_user_info 是 dict，键=skin_id 字符串）。已有则忽略。"""
    skins = d.setdefault("skin_with_user_info", {})
    if not isinstance(skins, dict):
        skins = d["skin_with_user_info"] = {}
    sid = str(skin_id)
    if sid not in skins:
        skins[sid] = {"skin_id": sid, "user_id": str(ui(d).get("id") or ""),
                      "is_read": "0"}
    return skins[sid]


def next_id(d, key):
    """给新行分配一个本地唯一 id（本地移植单机，够用；坏行跳过不抛异常）。"""
    rows = d.get(key) or []
    if not isinstance(rows, (list, tuple)):
        rows = rows.values() if isinstance(rows, dict) else []
    best = 5000000
    for r in rows:
        if not isinstance(r, dict):
            continue
        try:
            best = max(best, int(r.get("id") or 0))
        except (TypeError, ValueError, OverflowError):
            pass
    return str(best + 1)


def find_slot(d, key, **match):
    """在 list/dict 容器里按字段匹配取第一行；非 dict 行/坏容器安全跳过。"""
    rows = d.get(key) if isinstance(d, dict) else None
    if isinstance(rows, dict):
        rows = rows.values()
    elif not isinstance(rows, (list, tuple)):
        return None
    for row in rows:
        if not isinstance(row, dict):
            continue
        if all(str(row.get(k)) == str(v) for k, v in match.items()):
            return row
    return None


# Local allocation ceiling: do not generate identifiers outside signed 64-bit.
# This is not a claim about the client's exact accepted identifier width.
ITEM_ROW_ID_MAX = (1 << 63) - 1


def _normalize_item_id(value):
    """规范化 item 行 id：仅接受正整数/纯 ASCII 数字串；否则回 None。

    2026-12-24 复核：旧实现把非数字脏 id（"abc"/"+1"/" 7 "/Infinity）原样保留，
    客户端按整数解析仍会失败。这里与 repair_missing_item_ids 统一口径：
    非规范值按缺失处理并分配唯一数字 id。
    """
    if isinstance(value, bool) or value is None:
        return None
    # 限定为至多 19 位十进制；比较时去前导零，不改写唯一的旧 id。
    if isinstance(value, str):
        if len(value) > 19 or not value.isascii() or not value.isdigit():
            return None
        n = int(value)
        return str(n) if 0 < n <= ITEM_ROW_ID_MAX else None
    if isinstance(value, float) and not value.is_integer():
        return None
    if isinstance(value, (int, float)) and 0 < value <= ITEM_ROW_ID_MAX:
        return str(int(value))
    return None


def repair_missing_item_ids(d):
    """补齐 item_with_user_info 中缺失/空/0/非规范的行 id（幂等、确定性）。

    口径（**文档/规格口径，非本地反汇编明文证据**）：客户端
    GameData.ReadUserInfo 解析 item_with_user_info 时逐行读 item_id/number/id
    并注入道具表；缺 id 的行注入失败（item 3 = 快速制造契约，→
    quickDevelop=0、确认框弹「数量不够」）。本仓库现有 tools/_dis_ur.txt
    （ReadUserInfo 反汇编）与二进制字面量扫描未找到 get_quickDevelop 直接
    引用 item3 的证据，user_info.quickDevelop 也只是客户端本地扣减用的镜像
    （真实 l1.json 的 user_info 无该键，服务端不写它）；因此这里只按规格
    修复 item 行 id，不改 user_info。
    对缺失/空/0/非规范（非数字、带空白/符号、非有限浮点）的行分配
    「现有最大数字 id + 1」起的连续字符串数字 id，保证不与已有 id 冲突；
    已存在的规范 id 与 item_id/number/last_recover_time 原样保留（不改数量）。
    新增道具从 9000000 搜空位；修复旧档从当前最大 id 后补号，两者均避开
    现有合法编号。全零（含 '000'）是无效占位。非 dict 坏行按 rows_list
    政策清除、单独记录数量；返回值只数补号行。再次调用无差异时不改字段。
    """
    items = d.get("item_with_user_info")
    if items is None:
        return 0
    items = rows_list(d, "item_with_user_info")
    # 只维护实例编号；协议点数的归并由独立同步点负责。
    keep = {}
    pending = []
    for it in items:
        norm = _normalize_item_id(it.get('id'))
        if norm is None:
            pending.append(it)
        elif norm not in keep:
            keep[norm] = it
        elif it['id'] == norm and keep[norm]['id'] != norm:
            pending.append(keep[norm])  # 同值优先保留无前导零的规范串
            keep[norm] = it
        else:
            pending.append(it)
    next_id = max(map(int, keep), default=0) + 1
    occupied = set(keep)
    for it in pending:
        if next_id > ITEM_ROW_ID_MAX:
            next_id = 1
        while str(next_id) in occupied:
            next_id += 1
            if next_id > ITEM_ROW_ID_MAX:
                next_id = 1
        it['id'] = str(next_id)
        occupied.add(it['id'])
        next_id += 1
    changed = len(pending)
    if changed:
        log_note("item_with_user_info 补齐/归一缺失或非规范 id %d 行" % changed)
    return changed
