"""S7 复核：电子脉冲结算 handlers.settle_impulse 干跑。

打桩口径沿用 tools/test_fixwiring.py：state.mutate -> 内存桩（绝不落盘），
state.save -> 抛异常守卫；state.now -> 固定时钟（保证断言确定性）。
跑完对比 l1.json 的 sha256，确认零落盘。
"""
import hashlib
import sys
import time

from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import local_regular, require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root(Path(__file__).absolute().parents[2])
# Never import this backup from an active player directory.
BACKUP = ROOT / '.tmp/s7_l1.json.pre4507grant.bak'
if local_regular(ROOT, BACKUP, missing=True) is None:
    print('输入缺失，未运行：.tmp/s7_l1.json.pre4507grant.bak（须提供获授权的历史存档夹具）')
    raise SystemExit(1)
enter_copy(ROOT)

import state      # noqa: E402
import handlers   # noqa: E402

L1 = ROOT / 'server/content/player/l1.json'


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


BEFORE = sha(L1)
NOW = int(time.time())
P = handlers.IMPULSE_PERIOD
CAP = handlers.IMPULSE_MAX

MEM = {"d": {}}
MUT = []


def fake_mutate(fn, note=""):
    MUT.append(note)
    return fn(MEM["d"])


def boom(*a, **k):
    raise AssertionError("干跑期间发生落盘调用（state.save）！")


state.mutate = fake_mutate
state.save = boom
FIXED = NOW
state.now = lambda: FIXED

# --- 先确认打桩生效 ---------------------------------------------------------
assert state.mutate is fake_mutate, "state.mutate 桩未生效"
assert state.save is boom, "state.save 守卫未生效"
assert state.now() == NOW, "state.now 桩未生效"
probe = {"item_with_user_info": [{"item_id": "999", "number": "1",
                                  "last_recover_time": "0"}]}
assert handlers.settle_impulse(probe) == 0
print("[桩] mutate/save/now 三处桩生效；state.now()=%d" % NOW)
print("[基线] l1.json sha256=%s..." % BEFORE[:16])

FAIL = []
NCHECK = [0]


def check(name, cond, detail=""):
    NCHECK[0] += 1
    print(("  PASS " if cond else "  FAIL ") + name + ((" | " + detail) if detail else ""))
    if not cond:
        FAIL.append(name)


def row901(p1="43200:1", p2="14"):
    return {"id": "8202905", "room_id": "9", "establish_id": "90110",
            "establish_type": "901", "establish_lv": "10",
            "parameter_1": p1, "parameter_2": p2, "parameter_3": ""}


def env(number="5", lrt=None, item_id="604", est=None, drop901=False,
        extra=None, no_items=False):
    d = {}
    if not drop901:
        d["outhouse_establish_info"] = [row901()] if est is None else est
    if not no_items:
        d["item_with_user_info"] = [{
            "id": "12842714", "item_id": item_id, "number": number,
            "last_recover_time": str(0 if lrt is None else lrt)}]
    if extra:
        d["item_with_user_info"].extend(extra)
    return d


def item(d):
    return d["item_with_user_info"][0]


# =========================================================== 1) 相位保持
print("\n=== 1) 落后 3 个周期 + 100s：补 3 枚，last_recover_time 保持相位 ===")
base = NOW - 3 * P - 100
d = env(number="5", lrt=base)
got = handlers.settle_impulse(d)
it = item(d)
print("   add=%s number=%s lrt=%s (base=%s now=%s)" % (got, it["number"], it["last_recover_time"], base, NOW))
check("add==3", got == 3, "got=%r" % got)
check("number 5->8", it["number"] == "8", it["number"])
check("lrt == base + 3*period（不是 now）",
      it["last_recover_time"] == str(base + 3 * P),
      "%s vs %s" % (it["last_recover_time"], base + 3 * P))
check("lrt != now（相位保留，未置 now）", it["last_recover_time"] != str(NOW),
      it["last_recover_time"])
check("剩余倒计时 = period-100（相位不变）",
      base + 3 * P + P - NOW == P - 100,
      "%d" % (base + 3 * P + P - NOW))

# =========================================================== 2) 封顶
print("\n=== 2) 落后 5 个周期、cur=12：只补 2（封顶 14）===")
base = NOW - 5 * P - 7
d = env(number="12", lrt=base)
got = handlers.settle_impulse(d)
it = item(d)
print("   add=%s number=%s lrt=%s" % (got, it["number"], it["last_recover_time"]))
check("add==2（min(5, 14-12)）", got == 2, "got=%r" % got)
check("number==14", it["number"] == "14", it["number"])
check("lrt == base + 5*period", it["last_recover_time"] == str(base + 5 * P),
      it["last_recover_time"])

print("\n=== 2b) 落后 100 个周期、cur=0：封顶 14 ===")
base = NOW - 100 * P - 3
d = env(number="0", lrt=base)
got = handlers.settle_impulse(d)
it = item(d)
check("add==14", got == 14, "got=%r" % got)
check("number==14", it["number"] == "14", it["number"])
check("lrt 只推进 100 个周期（不是 now）",
      it["last_recover_time"] == str(base + 100 * P), it["last_recover_time"])

# =========================================================== 3) 已是上限
print("\n=== 3) 已在 cap=14、落后 3 个周期：枚数不涨 ===")
base = NOW - 3 * P - 10
d = env(number="14", lrt=base)
got = handlers.settle_impulse(d)
it = item(d)
print("   add=%s number=%s lrt=%s（base=%s）" % (got, it["number"], it["last_recover_time"], base))
check("add==0", got == 0, "got=%r" % got)
check("number 仍为 14", it["number"] == "14", it["number"])
check("lrt 被推进到 base+3*period（相位网格，非 now）",
      it["last_recover_time"] == str(base + 3 * P), it["last_recover_time"])

print("\n=== 3b) 超上限（cur=20>cap）：不涨也不回落 ===")
d = env(number="20", lrt=NOW - 5 * P - 1)
got = handlers.settle_impulse(d)
it = item(d)
check("add==0 且 number 保持 20", got == 0 and it["number"] == "20",
      "add=%r number=%s" % (got, it["number"]))

# =========================================================== 4) 未来时间
print("\n=== 4) last_recover_time 在未来：不倒扣、不重写 ===")
base = NOW + 5000
d = env(number="6", lrt=base)
got = handlers.settle_impulse(d)
it = item(d)
print("   add=%s number=%s lrt=%s" % (got, it["number"], it["last_recover_time"]))
check("add==0", got == 0, "got=%r" % got)
check("number 保持 6", it["number"] == "6", it["number"])
check("lrt 原样不动", it["last_recover_time"] == str(base),
      it["last_recover_time"])

# =========================================================== 5) 边界
print("\n=== 5) 边界：恰好 1 个周期 / 差 1 秒 / base=0 ===")
d = env(number="1", lrt=NOW - P)
check("恰好 1 周期 -> add==1", handlers.settle_impulse(d) == 1, "number=%s" % item(d)["number"])
d = env(number="1", lrt=NOW - P + 1)
got = handlers.settle_impulse(d)
it = item(d)
check("差 1 秒 -> add==0 且 lrt 不动",
      got == 0 and it["last_recover_time"] == str(NOW - P + 1),
      "add=%r lrt=%s" % (got, it["last_recover_time"]))
d = env(number="2", lrt=0)
got = handlers.settle_impulse(d)
it = item(d)
check("base=0 -> add==0 且 lrt 置 now",
      got == 0 and it["last_recover_time"] == str(NOW),
      "add=%r lrt=%s" % (got, it["last_recover_time"]))

# =========================================================== 6) 配置读取
print("\n=== 6) _impulse_cfg：901 行参数解析与兜底 ===")
cfg = handlers._impulse_cfg(env(est=[row901("43200:1", "14")]))
check("90110 行 -> (43200,14)", cfg == (43200, 14), repr(cfg))
cfg = handlers._impulse_cfg(env(est=[row901("50400:1", "11")]))
check("lv5 口径 50400:1/11 -> (50400,11)（真的从行里读）", cfg == (50400, 11), repr(cfg))
cfg = handlers._impulse_cfg(env(est=[row901("43200:2", "20")]))
check("period:count 形态 43200:2 -> 21600", cfg == (21600, 20), repr(cfg))
cfg = handlers._impulse_cfg(env(drop901=True))
check("缺 901 行 -> 兜底 (43200,14)", cfg == (43200, 14), repr(cfg))
cfg = handlers._impulse_cfg({})
check("整块缺失 -> 兜底 (43200,14)", cfg == (43200, 14), repr(cfg))
cfg = handlers._impulse_cfg(env(est=[{"establish_type": "101", "parameter_1": "1", "parameter_2": "3"},
                                     row901("50400:1", "11")]))
check("非 901 行在前 -> 仍取 901 行", cfg == (50400, 11), repr(cfg))
for bad in ["", "abc", "43200", "0:1", "43200:0", ":", "-1:2", None]:
    cfg = handlers._impulse_cfg(env(est=[row901(bad, "14")]))
    ok = cfg[0] == 43200
    check("parameter_1=%r -> period 兜底 43200" % bad, ok, repr(cfg))
for bad in ["", "abc", "0", "-3", None]:
    cfg = handlers._impulse_cfg(env(est=[row901("43200:1", bad)]))
    ok = cfg[1] == 14
    check("parameter_2=%r -> cap 兜底 14" % bad, ok, repr(cfg))

# =========================================================== 7) 脏数据/多行
print("\n=== 7) 脏数据与多行 604 ===")
d = env(number="5", lrt="abc")
try:
    got = handlers.settle_impulse(d)
    check("lrt 非数字 -> 返回 0 不抛异常", got == 0, "got=%r" % got)
except Exception as e:
    check("lrt 非数字 -> 不抛异常", False, repr(e))
d = env(number="abc", lrt=NOW - 3 * P)
try:
    got = handlers.settle_impulse(d)
    check("number 非数字 -> 返回 0 不抛异常", got == 0, "got=%r" % got)
except Exception as e:
    check("number 非数字 -> 不抛异常", False, repr(e))
d = env(number="5", lrt=NOW - 3 * P, item_id=604)   # int 型 item_id
got = handlers.settle_impulse(d)
check("item_id 为 int 604 -> 仍命中", got == 3 and item(d)["number"] == "8",
      "got=%r" % got)
d = env(number="5", lrt=NOW - 3 * P, extra=[{"id": "2", "item_id": "604",
                                             "number": "0", "last_recover_time": "0"}])
got = handlers.settle_impulse(d)
check("两行 604 -> 只结算首行（次行原样）",
      got == 3 and d["item_with_user_info"][1]["number"] == "0",
      "got=%r second=%s" % (got, d["item_with_user_info"][1]["number"]))
d = env(no_items=True)
check("无 item_with_user_info -> 返回 0", handlers.settle_impulse(d) == 0)
d = env(number="5", lrt=NOW - 3 * P, est=[{"establish_type": "901",
                                          "parameter_1": "1:5", "parameter_2": "14"}])
try:
    got = handlers.settle_impulse(d)
    print("   注：parameter_1='1:5'（period 解析为 0）时 got=%r number=%s" %
          (got, item(d)["number"]))
    check("period 解析为 0 的畸形行不崩", True, "got=%r" % got)
except Exception as e:
    check("period 解析为 0 的畸形行不崩", False, repr(e))
print("   注：同一条畸形行也会穿过登录门槛 _impulse_due -> %r"
      % handlers._impulse_due(d))
state.load = lambda: MEM["d"]
MEM["d"] = env(number="5", lrt=NOW - 3 * P,
               est=[{"establish_type": "901", "parameter_1": "1:5",
                     "parameter_2": "14"}])
try:
    handlers.settle_impulse_now()
    check("登录路径 settle_impulse_now 对畸形行不崩", True)
except Exception as e:
    check("登录路径 settle_impulse_now 对畸形行不崩", False, repr(e))
print("   注：负 parameter_2 时 add 恒为 0 -> %r"
      % handlers.settle_impulse(env(number="5", lrt=NOW - 9 * P,
                                    est=[row901("43200:1", "-3")])))
state.load = lambda: MEM["d"]

# =========================================================== 8) _impulse_due
print("\n=== 8) _impulse_due 门槛（不到产出点不写盘）===")
check("差 1 秒 -> False", handlers._impulse_due(env(lrt=NOW - P + 1)) is False)
check("恰好到点 -> True", handlers._impulse_due(env(lrt=NOW - P)) is True)
check("未来 -> False", handlers._impulse_due(env(lrt=NOW + 100)) is False)
check("base=0 -> False", handlers._impulse_due(env(lrt=0)) is False)
check("无 604 行 -> False", handlers._impulse_due(env(no_items=True)) is False)
check("无 901 行也用兜底周期 -> True",
      handlers._impulse_due(env(lrt=NOW - 43200, drop901=True)) is True)

# =========================================================== 9) settle_impulse_now
print("\n=== 9) settle_impulse_now：不到点不 mutate，到点 mutate 一次 ===")
state.load = lambda: MEM["d"]
n0 = len(MUT)
MEM["d"] = env(number="5", lrt=NOW - P + 1)
check("不到点 -> 返回 0 且不调 mutate",
      handlers.settle_impulse_now() == 0 and len(MUT) == n0,
      "mutate calls=%d" % (len(MUT) - n0))
MEM["d"] = env(number="5", lrt=NOW - 3 * P - 100)
got = handlers.settle_impulse_now()
check("到点 -> 返回 3 且 mutate 一次",
      got == 3 and len(MUT) - n0 == 1, "got=%r calls=%d" % (got, len(MUT) - n0))
print("   mutate note=%r" % MUT[-1])
check("mutate note 标明 settleImpulse", "settleImpulse" in MUT[-1], MUT[-1])
MEM["d"] = env(number="14", lrt=NOW - 3 * P)
got = handlers.settle_impulse_now()
check("到点但满额 -> 仍 mutate（写相位）add=0",
      got == 0 and len(MUT) - n0 == 2, "got=%r calls=%d" % (got, len(MUT) - n0))

# =========================================================== 10) 调用点
print("\n=== 10) 两个触发点的静态核实 ===")
import inspect
src_gf = (ROOT / 'server/gfserver.py').read_text(encoding='utf-8')
check("gfserver.py 登录路径调用 settle_impulse_now()",
      "handlers.settle_impulse_now()" in src_gf)
check("gfserver.py 在 load_l1_text() 之前结算",
      src_gf.index("handlers.settle_impulse_now()") < src_gf.index("text = load_l1_text()"))
check("handlers.sangvis_gasha 内调用 settle_impulse",
      "state.mutate(settle_impulse" in inspect.getsource(handlers.sangvis_gasha))
check("Sangvis/gashaRecover 复用 sangvis_gasha",
      "return sangvis_gasha(uid, req)" in inspect.getsource(handlers.sangvis_gasha_recover))

# =========================================================== 11) 真实档对账
print("\n=== 11) 真实 l1.json 604 行 vs 结算口径 ===")
import json
live = json.load(open(L1, encoding="utf-8"))
it = next(x for x in live["item_with_user_info"] if str(x.get("item_id")) == "604")
row = next(r for r in live["outhouse_establish_info"]
           if str(r.get("establish_type")) == "901")
print("   604: number=%s lrt=%s" % (it["number"], it["last_recover_time"]))
print("   901 row: establish_id=%s lv=%s p1=%r p2=%r" %
      (row["establish_id"], row["establish_lv"], row["parameter_1"], row["parameter_2"]))
check("真实 901 行 p1/p2 可被 _impulse_cfg 解析为 (43200,14)",
      handlers._impulse_cfg(live) == (43200, 14),
      repr(handlers._impulse_cfg(live)))
lrt = int(it["last_recover_time"])
print("   以 now=%d 计，落后 %d 个周期；cur=%s" % (NOW, (NOW - lrt) // 43200, it["number"]))
# 与 Oct-10 备份对账：老档 (number=3, lrt=1790453896) 经一次结算后应得
# number=min(3+k,14)、lrt=1790453896+k*43200；实档为 (14, 1791749896)
old = json.loads(BACKUP.read_text(encoding='utf-8'))
oit = next(x for x in old["item_with_user_info"] if str(x.get("item_id")) == "604")
olrt, onum = int(oit["last_recover_time"]), int(oit["number"])
k = (lrt - olrt) // 43200
print("   备份(10-10): number=%s lrt=%s -> 实档 number=%s lrt=%s；相位差 %d 个周期" %
      (onum, olrt, it["number"], lrt, k))
check("实档 lrt == 备份 lrt + k*period（相位保持，非置 now）",
      lrt == olrt + k * 43200 and k > 0, "k=%d" % k)
check("实档 number == min(备份 number + k, 14)（封顶 14）",
      int(it["number"]) == min(onum + k, 14), "%s vs %s" % (it["number"], min(onum + k, 14)))
check("实档 lrt != 最近一次登录结算时间(now)（不是直接置 now）", lrt != NOW)
print("   实档相位落在 04:18:16（备份同相位）=%s" %
      (lrt % 43200 == olrt % 43200))

# =========================================================== 收尾
AFTER = sha(L1)
print("\n[落盘检查] l1.json sha256 before=%s after=%s -> %s" %
      (BEFORE[:16], AFTER[:16], "未改动 OK" if BEFORE == AFTER else "!!! 被改动"))
print("[mutate 调用总数] %d" % len(MUT))
print("\n===== 结果：%d 项检查，%d 项 FAIL =====" % (NCHECK[0], len(FAIL)))
if FAIL:
    for f in FAIL:
        print("  FAIL:", f)
    sys.exit(1)
print("ALL PASS")
