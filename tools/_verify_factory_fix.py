"""本轮（批次1-3 ~ 3-15）服务端改动的**离线口径自检**。

只调用**纯函数**（表读取 / 曲线计算 / 响应构造 / 配置解析）与只读 handler；
**绝不调用会写 L1 的 handler**（state.mutate 会原子落盘 content/player/l1.json）。
唯一的副作用：_adaptive_pick_pets 在 5049 缺表时会往 l1.changes.log 追加一行
（state.log_note 只写变更日志、不写 L1），本脚本会显式指出。

用法：python tools/_verify_factory_fix.py   （全过 exit 0，失败打印差异 exit 1）
"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_isolation import local_regular, require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())

import handlers  # noqa: E402
import gfserver   # noqa: E402

# ---------------------------------------------------------------- 写盘守卫
# 本脚本的硬约束：只读。任何会落存档的入口（state.mutate / state.save /
# _save_mails）在导入后立即被替换成抛异常的守卫 —— 万一以后有人往这里加
# 「带 handler 的断言」，会当场 RuntimeError 而不是静默改掉实存 L1/mail。
# （事故背景：handlers._save_mails 走的是硬编码 _MAIL_PATH，不是 MAIL_FILE，
#  只改 MAIL_FILE 的沙箱化仍会写到实存 mail.json。）
class _BlockedWrite(RuntimeError):
    pass


def _forbidden(*a, **k):
    raise _BlockedWrite("自检脚本禁止落盘：state.mutate/save/_save_mails 不可调用")


handlers.state.mutate = _forbidden
handlers.state.save = _forbidden
handlers._save_mails = _forbidden

OK, FAIL = [], []


def check(name, cond, detail=""):
    if cond:
        OK.append(name)
        print("  [PASS] %s" % name)
    else:
        FAIL.append((name, detail))
        print("  [FAIL] %s   %s" % (name, detail))


def eq(name, got, want):
    check(name, got == want, "got=%r want=%r" % (got, want))


D = handlers.l1()          # 只读（mtime 缓存），不落盘

print("=" * 78)
print("A. 批次3-12 电池口径（容器上限 80×maxdorm / build_coin_flag = 时段反转后的语义）")
print("=" * 78)
eq("容器上限 = 80 × maxdorm", handlers._bc_container_max(D),
   80 * int(D["user_info"]["maxdorm"]))
check("容器上限 != BUILD_COIN_MAX(9999)",
      handlers._bc_container_max(D) != handlers.BUILD_COIN_MAX,
      "容器 %s vs 总上限 %s" % (handlers._bc_container_max(D), handlers.BUILD_COIN_MAX))
day = handlers._bj_day_start(handlers.state.now())
eq("时段 10:00 在内", bool(handlers._bc_period_now(day + 10 * 3600)), True)
eq("时段 13:59 在内", bool(handlers._bc_period_now(day + 13 * 3600 + 59 * 60)), True)
eq("时段 14:00 在外（右开）", bool(handlers._bc_period_now(day + 14 * 3600)), False)
eq("时段 18:00 在内", bool(handlers._bc_period_now(day + 18 * 3600)), True)
eq("时段 23:59 在内", bool(handlers._bc_period_now(day + 23 * 3600 + 59 * 60)), True)
# 表值 dorm_build_coin_range_time = "10,11,12,13|18,...,24"（24 = 当天 24:00）：
# 收取窗口不跨零点 → 次日 00:30 不在内（计划文档口径：10:00-13:59 / 18:00-23:59）。
eq("跨零点尾段（次日00:30）不在内（表值 18..24 不跨零点）",
   bool(handlers._bc_period_now(day + 24 * 3600 + 1800)), False)
eq("次日 01:00 在外", bool(handlers._bc_period_now(day + 25 * 3600)), False)
# flag 语义反转：旧口径 =「容器非空」，新口径 =「在时段内 且 本时段未收过」
fake = {"dorm_build_coin": {"1": {"accrued": 999, "ts": day + 10 * 3600}}}
eq("flag：在晚间时段内+本时段未收 → 可收",
   handlers._bc_can_get(fake, "1", day + 19 * 3600), True)
eq("flag：同一时段内已收过 → 不可收",
   handlers._bc_can_get({"dorm_build_coin": {"1": {"ts": day + 19 * 3600 + 60}}},
                        "1", day + 19 * 3600 + 120), False)
eq("flag：不在任何时段 → 不可收（与容器是否非空无关）",
   handlers._bc_can_get(fake, "1", day + 16 * 3600), False)
eq("flag：容器非空但不在时段 → 不可收（这就是「反转」）",
   handlers._bc_can_get({"dorm_build_coin": {"1": {"accrued": 800, "ts": 0}}},
                        "1", day + 16 * 3600), False)
# _bc_hours / _bc_amount（契约点名要跑的两个纯函数）。
# _bc_hours 数的是**产出窗口**（BC_PRODUCE_PERIODS = [0,10)+[14,18)）：批次3-12
# 计划口径（用户确认）＝收取窗口 10:00-13:59 / 18:00-23:59 内**不产出**。
eq("_bc_hours 收取窗口内 10:00→14:00 = 0h（窗口内不产出）",
   handlers._bc_hours(day + 10 * 3600, day + 14 * 3600), 0.0)
eq("_bc_hours 产出窗口 14:00→18:00 = 4h",
   handlers._bc_hours(day + 14 * 3600, day + 18 * 3600), 4.0)
eq("_bc_hours 反向区间 (t1<=t0) = 0h",
   handlers._bc_hours(day + 14 * 3600, day + 10 * 3600), 0.0)
_long = {"user_info": {"maxdorm": "10"}, "furniture_with_user_info": [],
         "dorm_build_coin": {"1": {"accrued": 790, "ts": day - 3 * 86400}}}
eq("_bc_amount 长时间累积 → 封顶在容器上限 800",
   handlers._bc_amount(_long, "1"), 800)
eq("_bc_amount 刚收过 (ts=now, hours=0) → 原样返回 accrued",
   handlers._bc_amount({"user_info": {"maxdorm": "10"},
                        "furniture_with_user_info": [],
                        "dorm_build_coin": {"1": {"accrued": 123,
                                                  "ts": handlers.state.now()}}},
                       "1"), 123)
check("_bc_amount 永不超容器上限",
      handlers._bc_amount(_long, "1") <= handlers._bc_container_max(_long),
      handlers._bc_amount(_long, "1"))
# 产出窗口自洽：整日产出 = 收取窗口（4h+6h=10h）的补集 = 14h。
# （旧 NOTE 里的「晚间窗口恒空 blocker①」已解除：_bc_hours 数的是产出窗口，
#   晚间 18:00-23:59 是收取时段本就不产出；_bc_hours(18:00,次日01:00)=1.0h
#   是次日 00:00-01:00 的正常产出，不是缺陷。）
eq("_bc_hours 整日产出 = 14h（收取窗口 10h 的补集）",
   handlers._bc_hours(day, day + 86400), 14.0)
print()

print("=" * 78)
print("B. 批次3-14 优势名单（10 人形 = 2×5★+3×4★+3×3★+2×2★；4 宠物）")
print("=" * 78)
# _adaptive_pick_pets 在 5049 缺表时会走 state.log_note 留痕（只写 l1.changes.log，
# 不写 L1）——自检脚本不该污染审计日志，这里把它临时换成 no-op（口径不变）。
_real_log_note = handlers.state.log_note
handlers.state.log_note = lambda *a, **kw: None
pool = handlers._adaptive_gun_pool()
# 2026-10-17 定案（docs/ANDROID_SERVER_PREREQUISITES.md）：5005 col47
# is_additional=1 的联动/合作角色不进优势人形池 → 基础池 458 → 418
# （40 个 5★ 联动枪出局：202 → 162；2/3/4★ 不受影响）。
eq("池按 rank 分桶 = {2:33,3:98,4:125,5:162}（剔除联动角色后共 418）",
   {k: len(v) for k, v in sorted(pool.items())}, {2: 33, 3: 98, 4: 125, 5: 162})
check("池里没有 6★/1★", 6 not in pool and 1 not in pool, sorted(pool))
rnd = random.Random(handlers._explore_week()[0])
guns = handlers._adaptive_pick_guns(rnd)
rank_of = {int(r[0]): int(r[10]) for r in handlers.stc("5005")["rows"]}
mix = {}
for g in guns:
    mix[rank_of[g]] = mix.get(rank_of[g], 0) + 1
eq("抽 10 把", len(guns), 10)
eq("星级配比 = {5:2, 4:3, 3:3, 2:2}", dict(sorted(mix.items(), reverse=True)),
   {5: 2, 4: 3, 3: 3, 2: 2})
check("全部 id < 9000（无 MOD/NPC/换弹皮肤枪）",
      all(g < handlers.ADAPTIVE_GUN_MAX_ID for g in guns), sorted(guns))
by_type, all_pets = handlers._adaptive_pet_pool()
eq("救助站宠物池 = 48 行", len(all_pets), 48)
pets = handlers._adaptive_pick_pets(random.Random(202642))
eq("抽 4 个宠物", len(pets), 4)
check("宠物均来自 48 行池", set(pets) <= set(all_pets), pets)
ad1 = handlers._explore_adaptive(D, now=1791748800)
ad2 = handlers._explore_adaptive(D, now=1791748800)
eq("同周结果恒定", ad1, ad2)
eq("guns 是字符串数组", all(isinstance(x, str) for x in ad1["guns"]), True)
eq("pets 是整数数组", all(isinstance(x, int) for x in ad1["pets"]), True)
check("跨周名单变化",
      handlers._explore_adaptive(D, now=1791748800 + 7 * 86400)["start_time"]
      != ad1["start_time"], ad1["start_time"])
handlers.state.log_note = _real_log_note
print()

print("=" * 78)
print("C. 批次3-15 每日答谢邮件（148 池 / 标题键 / end_time=start+24h）")
print("=" * 78)
want_pool = set(range(301, 379)) | set(range(1011, 1081))
eq("奖池 = 301..378 ∪ 1011..1080（148 个）", set(handlers.DAILY_MAIL_POOL), want_pool)
eq("奖池大小 = 148", len(handlers.DAILY_MAIL_POOL), 148)
# 标题口径：语言表里 prize-1<7位id> 的文本必须是「格琳娜的每日答谢礼物」
LABELS = Path(__file__).absolute().parents[1] / '.tmp/ui_labels.txt'
if local_regular(LABELS.parents[1], LABELS, missing=True):
    titled = set()
    for line in LABELS.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0] == "prize" and \
                parts[2] == "格琳娜的每日答谢礼物":
            key = parts[1]
            if key.startswith("prize-1") and key[7:].isdigit():
                titled.add(int(key[7:]))
    eq("语言表里该标题的 id 集合 == 奖池", titled, want_pool)
    eq("语言表命中 148 条", len(titled), 148)
    bad = [i for i in handlers.DAILY_MAIL_POOL if i not in titled]
    check("奖池里每个 id 都带正确标题", not bad, bad)
else:
    # ui_labels.txt 随 2026-10-19 `D:\claude\gf\port` 清空丢失（README_RESTORE.md
    # 的重建清单没有语言表，盘上无副本）。148 池口径的定案证据改由两处承担：
    # ① 计划文档明文区间 301-378、1011-1080（上面两条奖池断言已对照）；
    # ② handlers.py DAILY_MAIL_POOL 注释记录了当时的抽取过程（awk 148 条命中）。
    # 不再作为 FAIL；改用 prize_full 做替代核对：148 个 id 必须都有表行。
    print("  [SKIP] 语言表 ui_labels.txt 不在盘（2026-10-19 port 清空，未随 "
          "README_RESTORE 重建）：%s" % LABELS)
    _pf = handlers.stc("prize_full")
    _pf_rows = _pf if isinstance(_pf, list) else (_pf.get("rows") or [])
    _pf_ids = set()
    for _r in _pf_rows:
        try:
            _pf_ids.add(int(_r.get("id") or 0))
        except (TypeError, ValueError):
            continue
    check("148 池 id 全部在 prize_full 表（语言表丢失后的替代核对）",
          set(handlers.DAILY_MAIL_POOL) <= _pf_ids,
          sorted(set(handlers.DAILY_MAIL_POOL) - _pf_ids)[:8])
picks = [handlers._daily_mail_prize() for _ in range(200)]
check("抽 200 次全部落在 148 池内",
      all(p in handlers.DAILY_MAIL_POOL for p in picks),
      [p for p in picks if p not in handlers.DAILY_MAIL_POOL])
row = handlers._daily_mail_row(1015, "9900001", 1792000000, [])
eq("title = prize-1<07d>", row["title"], "prize-10001015")
eq("content = prize-2<07d>", row["content"], "prize-20001015")
eq("end_time = start + 86400", int(row["end_time"]) - int(row["start_time"]), 86400)
eq("行字段数 = 34（官方样本同）", len(row), 34)
eq("DAILY_MAIL_TTL = 86400", handlers.DAILY_MAIL_TTL, 86400)
print()

print("=" * 78)
print("D. 批次1-3 回收拆解 / 批次1-5 三改 / 批次1-4 技能训练")
print("=" * 78)
eq("回收：4★ M1873(5005 id1) 四资源取原值 [2,2,2]",
   handlers._gun_retire_refund(1), {"mp": 2, "ammo": 2, "mre": 2})
eq("回收：3★ Sten(id29) = [5,5,2]",
   handlers._gun_retire_refund(29), {"mp": 5, "ammo": 5, "mre": 2})
eq("回收：核心表 2★..6★ = 0/1/3/5/10",
   [handlers._gun_retire_core(s) for s in (2, 3, 4, 5, 6)], [0, 1, 3, 5, 10])
eq("回收：rank4 核心 = 3（实机预览「核心 3」）", handlers._gun_retire_core(4), 3)
eq("三改：MOD 变体 id 规范化 20002 → 2", handlers._mindupdate_base_id(20002), 2)
eq("三改：基础 id 不变 29 → 29", handlers._mindupdate_base_id(29), 29)
cost1 = handlers._mindupdate_cost(29, 1)
eq("三改：base id 查得到第 1 档料", cost1, {10: 15, 45: 200})
eq("三改：MOD 变体 id 也能查到同一档（规范化生效）",
   handlers._mindupdate_cost(20029, 1), cost1)
eq("三改：等级门槛 第3档 = 115", handlers._mindupdate_level_req(3)[0], 115)
# G5/G8 扩展：妖精 type=2 / 融合势力 type=3 也是训练行（写入端 handlers.py
# upgrade_act_info type=2/3，结算端 settle_gun_upgrade docstring：
# 「type 1/2/3 都在这里结算，避免到点训练不落账」）→ 到点的 1/3 都结算。
settle_src = {"upgrade_act_info": [
    {"type": "1", "upgrade_slot": "1", "gun_with_user_id": "1",
     "skill": "1", "to_level": "9", "end_time": "1"},
    {"type": "3", "upgrade_slot": "2", "gun_with_user_id": "1",
     "skill": "1", "to_level": "9", "end_time": "1"}]}
n = handlers.settle_gun_upgrade(settle_src)
eq("技能训练：到点结算 type 1/3 都结算（G5/G8 扩展后 type=2/3 也是训练行）",
   (n, len(settle_src["upgrade_act_info"])), (2, 0))
settle_future = {"upgrade_act_info": [
    {"type": "1", "upgrade_slot": "1", "gun_with_user_id": "1",
     "skill": "1", "to_level": "9", "end_time": str(handlers.state.now() + 3600)},
    {"type": "3", "upgrade_slot": "2", "gun_with_user_id": "1",
     "skill": "1", "to_level": "9", "end_time": str(handlers.state.now() + 3600)}]}
n_f = handlers.settle_gun_upgrade(settle_future)
eq("技能训练：未到点的行原样保留（不提前结算）",
   (n_f, len(settle_future["upgrade_act_info"])), (0, 2))
check("技能训练：Gun/quickUpgrade 已注册且是明文 ack",
      "Gun/quickUpgrade" in handlers.HANDLERS
      and "Gun/quickUpgrade" in gfserver.PLAIN_ACK_ROUTES)
check("技能训练：两个别名已并入 gun_finish_upgrade",
      handlers.HANDLERS["Gun/finishUpgrade"]
      is handlers.HANDLERS["Gun/skillUpgradeFinish"]
      is handlers.HANDLERS["Gun/finishSkillUpgrade"])
print()

print("=" * 78)
print("E. 批次2-6 装备强化 / 批次2-7 装备校准")
print("=" * 78)
# 2026-10-16 返修：5038 不在盘时改用 _EQUIP_RANK_FALLBACK（真表 496 项逐项拷入）
# ——旧口径是「缺表就整单拒绝」，直连复验里这正是 Equip/eatEquip 的失败原因。
# 2026-10-16 返修（5038 缺表不再整单拒绝）+ factory_research.md §5.1 重写：
# basic 不乘 equip_exp_rate、不乘 0.8；0.8 只乘食物自带 equip_exp（≥1 才加）；
# 同种 ×same_equip_exp_rate(3)；胶囊单独 floor 后相加。
eq("强化：3★ 食物异种 → 100（basic 不乘 0.8/rate；5038 缺表时走回退表同值）",
   handlers._equip_strengthen_exp(D, {"equip_id": "39"},
                                  [{"equip_id": "14"}], 0), 100)
eq("强化：回退 rank 表 496 项，抽查 14/274/66",
   (len(handlers._EQUIP_RANK_FALLBACK), handlers._EQUIP_RANK_FALLBACK.get(14),
    handlers._EQUIP_RANK_FALLBACK.get(274), handlers._EQUIP_RANK_FALLBACK.get(66)),
   (496, 3, 5, 5))
real_stc = handlers.stc
fake5038 = [[0] * 54, [0] * 54, [0] * 54]
fake5038[0][0], fake5038[0][3] = 65, 3      # 3★ 食物
fake5038[1][0], fake5038[1][3] = 90, 5      # 目标 5★
fake5038[2][0], fake5038[2][3] = 91, 5      # 5★ 食物
handlers.stc = lambda name: (fake5038 if name == "5038" else real_stc(name))
eq("强化：3★ 异种 → 100（§5.1：basic 不乘 rate/0.8，0.8 只乘自带经验）",
   handlers._equip_strengthen_exp(D, {"equip_id": "90"},
                                  [{"equip_id": "65"}], 0), 100)
eq("强化：3★ 同种 → 100×same_equip_exp_rate(3) = 300",
   handlers._equip_strengthen_exp(D, {"equip_id": "65"},
                                  [{"equip_id": "65"}], 0), 300)
eq("强化：3★ 异种+自带经验10 → 100+ceil(0.8×10) = 108",
   handlers._equip_strengthen_exp(D, {"equip_id": "90"},
                                  [{"equip_id": "65", "equip_exp": 10}], 0), 108)
eq("强化：5★ 异种 → 300（basic_equip_exp[5]=300，不乘 rate/0.8）",
   handlers._equip_strengthen_exp(D, {"equip_id": "90"},
                                  [{"equip_id": "91"}], 0), 300)
eq("强化：纯胶囊 5 个 → 5×100 = 500",
   handlers._equip_strengthen_exp(D, {"equip_id": "90"}, [], 5), 500)
handlers.stc = real_stc
eq("校准：点券档位 0→5 / 1→10 / 2→15",
   [handlers._equip_adjust_cost(i)[1] for i in (0, 1, 2)], [5, 10, 15])
eq("校准：资源成本 = 100/100/100/30",
   handlers._equip_adjust_cost(0)[0], {"mp": 100, "ammo": 100, "mre": 100, "part": 30})
eq("校准：曲线 exp 32800 → 等级 10（L1 回归样例）",
   handlers._equip_level_of(32800), 10)
eq("校准：曲线 exp 49 → 等级 0", handlers._equip_level_of(49), 0)
eq("新装备行键数 = 23（官方样本同）", len(handlers._new_equip_row({}, 1)), 23)
print()

print("=" * 78)
print("F. 批次2-8 妖精 / 批次2-9 组件强化 / 批次2-9附 taskInfo")
print("=" * 78)
eq("妖精：special_fairy_quickinput = 10",
   handlers._fairy_quickinput(), 10)
eq("妖精：新妖精行键集（19 键）",
   len(handlers._new_fairy_row({"user_info": {"id": "1"}}, 6)), 19)
# G10 纠偏：_fairy_pool 返回 (fairy_id, rank) 元组列表（旧版是裸 id 列表，
# 只用已收集列表导致新妖精永远滚不出的闭环池，见 _fairy_pool docstring）。
eq("妖精：制造池全部 < 1000（排除特殊妖精；池元素是 (id, rank) 元组）",
   all(0 < fid < 1000 for fid, _rk in handlers._fairy_pool(D)), True)
eq("妖精：默认天赋取自同 fairy_id 的 L1 行（6 → 910102）",
   handlers._fairy_default_passive_skill(D, 6), 910102)
eq("妖精：info 行键集",
   sorted(handlers._fairy_info_row(D, 6, 2)),
   ["equip_id", "equip_ids", "fairy_id", "passive_skill", "quality_lv",
    "slot", "type"])
for k in ("Fairy/adjustConfirm", "Fairy/changeLock", "Fairy/changeSkin",
          "Fairy/modUpdate"):
    check("妖精：%s 是明文 ack" % k, k in gfserver.PLAIN_ACK_ROUTES)
check("妖精：Fairy/develop 不是明文 ack",
      "Fairy/develop" not in gfserver.PLAIN_ACK_ROUTES)
eq("组件：经验道具表含 60→100", handlers._vehicle_component_exp_item().get(60), 100)
eq("组件：阈值 32660 → 等级 10", handlers._vehicle_component_lv_of(32660), 10)
eq("组件：阈值 600 → 等级 1", handlers._vehicle_component_lv_of(600), 1)
eq("组件：exp=0 → 等级 0", handlers._vehicle_component_lv_of(0), 0)
cresp = handlers._vehicle_component_resp(D["vehicle_component_with_user_info"]["5097470"])
check("组件：响应 id 是 int（客户端 get_Long 无守卫）",
      isinstance(cresp.get("id"), int), type(cresp.get("id")))
check("组件：get_Int 的键都是数字",
      all(isinstance(cresp[k], int) for k in handlers.VEHICLE_COMPONENT_INT_KEYS
          if k in cresp))
check("组件：roll_* 是字符串",
      all(isinstance(cresp[k], str) for k in handlers.VEHICLE_COMPONENT_STR_KEYS
          if k in cresp))
check("组件：不发客户端不读的 skin", "skin" not in cresp)
ti = handlers.dispatch("Vehicle/taskInfo", "9900001", {})   # 只读，不写 L1
eq("taskInfo：vehicle_unlock_task_info 是空对象",
   ti.get("vehicle_unlock_task_info"), {})
check("taskInfo：该键是 dict（get_Keys 只对 Object 成立）",
      isinstance(ti.get("vehicle_unlock_task_info"), dict))
print()

print("=" * 78)
print("G. 批次2-10 融合势力解析 / 批次2-11 铁血送礼 exp / 批次3-13 备用宿舍")
print("=" * 78)
curve = handlers._sangvis_exp_curve()
eq("解析：曲线 100 档", len(curve), 100)
eq("解析：Σ 曲线 = game_config max_sangvis_exp",
   sum(curve), handlers._game_config_int("max_sangvis_exp", 0))
bad = [(r["id"], r.get("sangvis_level"), r.get("sangvis_exp"),
        handlers._sangvis_level_of(int(r.get("sangvis_exp") or 0)))
       for r in D["sangvis_with_user_info"]
       if str(r.get("sangvis_level")) != str(
           handlers._sangvis_level_of(int(r.get("sangvis_exp") or 0)))]
check("解析：L1 全 %d 行等级拟合 0 mismatch" % len(D["sangvis_with_user_info"]),
      not bad, bad[:5])
eq("解析：exp 钳位值 = 3255500", handlers._game_config_int("max_sangvis_exp", 0),
   3255500)
check("解析：Sangvis/resolution 是明文 ack",
      "Sangvis/resolution" in gfserver.PLAIN_ACK_ROUTES)
eq("送礼：400001 的 (favor, exp) = (0, 3000)", handlers._gift_row_vals(400001),
   (0, 3000))
eq("送礼：100003 的 (favor, exp) = (10000, 0)", handlers._gift_row_vals(100003),
   (10000, 0))
eq("送礼：未知道具回 None", handlers._gift_row_vals(999999), None)
eq("备用宿舍：房间 = 101..106", handlers._dorm_spare_ids(D),
   ["101", "102", "103", "104", "105", "106"])
eq("备用宿舍：默认装修 = 207 墙 + 204 地板 @(0,0)",
   handlers._spare_dorm_decoration(), [(207, 0, 0), (204, 0, 0)])
check("备用宿舍：Dorm/spare_exchange 是明文 ack",
      "Dorm/spare_exchange" in gfserver.PLAIN_ACK_ROUTES)
check("备用宿舍：name_list / name_modify 不是明文 ack（它们读 JSON）",
      "Dorm/spare_name_list" not in gfserver.PLAIN_ACK_ROUTES
      and "Dorm/spare_name_modify" not in gfserver.PLAIN_ACK_ROUTES)
check("备用宿舍：三个端点都已注册",
      all(k in handlers.HANDLERS for k in
          ("Dorm/spare_name_list", "Dorm/spare_name_modify", "Dorm/spare_exchange")))
print()

print("=" * 78)
print("H. 既有口径回归（本轮未改但被上面改动依赖）")
print("=" * 78)
# 扩编核心成本（批次1-5 实机 5 点：M327 5★×1→15、Zas 5★×2→15、X95 5★×3→30、
# 四式 4★×3→18、蝎式 3★×4→9；序列 = 1,1,2,3）
eq("_combine_core_cost 星级核心值 1..5★", [handlers._combine_star_core(s) for s in
                                           (1, 2, 3, 4, 5)], [15, 1, 3, 9, 15])
eq("_combine_core_cost 实机五点 5★×1/5★×2/5★×3/4★×3/3★×4",
   [handlers._combine_core_cost(*a) for a in
    ((5, 1, 0), (5, 2, 0), (5, 3, 0), (4, 3, 0), (3, 4, 0))],
   [15, 15, 30, 18, 9])
eq("_combine_core_cost 副本抵足 → 0", handlers._combine_core_cost(5, 3, 2), 0)
# 强化增益 floor(Σ ratio × gun_grow_N)（ratio = S/(S + gun_grow_M/2)）
eq("_feed_gains 空料 → 四维 0", handlers._feed_gains([]),
   {"pow": 0, "rate": 0, "hit": 0, "dodge": 0})
_food1 = [{"gun_id": "2", "pow": 100, "hit": 100, "dodge": 100, "rate": 100}]
eq("_feed_gains 单只 → 四维 0（累计不足 1 点）", handlers._feed_gains(_food1),
   {"pow": 0, "rate": 0, "hit": 0, "dodge": 0})
eq("_feed_gains 两只同料 → 四维 1", handlers._feed_gains(_food1 * 2),
   {"pow": 1, "rate": 1, "hit": 1, "dodge": 1})
check("_feed_gains 单调不减（料越多增益不减）",
      all(handlers._feed_gains(_food1 * (n + 1))[k] >= handlers._feed_gains(_food1 * n)[k]
          for n in range(1, 5) for k in handlers.GUN_FEED_KEYS))
eq("rank 表：5005 id1 = rank4", handlers._gun_rank_of(1), 4)
eq("rank 表：5005 id29 = rank3", handlers._gun_rank_of(29), 3)
check("PLAIN_ACK_ROUTES 里的路由都已注册 handler",
      all(k in handlers.HANDLERS for k in gfserver.PLAIN_ACK_ROUTES),
      sorted(k for k in gfserver.PLAIN_ACK_ROUTES if k not in handlers.HANDLERS))
try:
    handlers.state.mutate(lambda d: None, "guard-selfcheck")
    _guard = False
except _BlockedWrite:
    _guard = True
check("写盘守卫已生效（state.mutate 调用即报错，不会静默改存档）", _guard)
print()

print("=" * 78)
print("I. 返修：5038/5049/5001 回退表（表不在盘也能算出与真表同值）")
print("=" * 78)
eq("专属装备回退表 25 行", len(handlers._EXCLUSIVE_EQUIP_FALLBACK), 25)
eq("专属装备映射 54/2/29/57/75/26 → 91/485/487/60/61/62",
   [handlers._exclusive_equip_id(x) for x in (54, 2, 29, 57, 75, 26)],
   [91, 485, 487, 60, 61, 62])
eq("专属装备：未命中的枪 → 0", handlers._exclusive_equip_id(999), 0)
eq("宠物类别回退表 48 项", len(handlers._PET_TYPE_FALLBACK), 48)
_bt, _allp = handlers._adaptive_pet_pool()
eq("宠物四类池 = 11/19/8/10", {k: len(v) for k, v in _bt.items()},
   {"1001": 11, "1002": 19, "1003": 8, "1004": 10})
_fr = {str(f.get("id")): int(f.get("bonus_id") or 0)
       for f in handlers.stc("furniture")}
_pick = handlers._adaptive_pick_pets(random.Random(202642))
eq("宠物四类各 1",
   sorted(handlers._PET_TYPE_FALLBACK.get(_fr.get(str(x), 0)) for x in _pick),
   ["1001", "1002", "1003", "1004"])
eq("技能回退：608 个可达组 → 6 种轮廓",
   (sum(len(g) for g in handlers._SKILL_GROUPS_BY_PROFILE),
    len(handlers._SKILL_PROFILES)), (608, 6))
eq("技能回退：_skill_train_plan('369',1,6,7)",
   handlers._skill_train_plan("369", 1, 6, 7), (36000, 1, {2: 300}))
eq("技能回退：5005 实机那把的 lv7 (time,币种,数量)",
   handlers._skill_level_cfg(750545, 7), (36000, 2, 300))
eq("技能回退：1-5 级 0 秒（不扣快速契约）",
   handlers._skill_train_plan("369", 1, 0, 5)[1], 0)
print()

print("=" * 78)
print("结果：PASS %d / FAIL %d" % (len(OK), len(FAIL)))
if FAIL:
    print("失败项：")
    for name, detail in FAIL:
        print("  - %s   %s" % (name, detail))
print("=" * 78)
sys.exit(1 if FAIL else 0)
