"""好友系统 / 支援梯队验收脚本（不启动服务端，直接调 handler 函数）。

用法（任意 CWD）:
    python tools/friend_audit.py

做九件事：
  1. Friend/list：99 个好友、uid 唯一、Friend::.ctor 必读字段齐全且类型正确。
  2. Friend/usercard：有详情好友（202572）名片非空；无详情好友（2218812）
     也返回全部根键（card_id=0 / intro=""），team_info 是与支援梯队补位同
     口径的确定性占位 10 行（group 1/2 各 5，实例 id 走 780000000 隔离段，
     不是好友真实配队）。
  3. Friend/visit：好友家具布局非空、含地板 204 / 墙纸 207；build_coin_flag =
     好友 max_dorm；自己（社交 id 2184747）回 L1 真实家具与自己容器可收取值。
  4. Friend/praise：首次 +10 道具 508；同一好友当日第二次拒绝；未知好友拒绝；
     点赞每日总上限 10；访问里的 praise_num 随成功点赞递增。
  5. Dorm/get_build_coin + 好友 v_user_id：电池 = 对方 max_dorm，入道具 506；
     同一好友第二次拒绝；道具满 9999 时 reason=cap 且**不消耗**当日次数，
     降到有空间后可重试；每日总上限 10；不触碰自己的电池容器/房间。
  6. Friend/teamGuns：只发 friends.json 的真实行——35 行枪（5 个好友、每组
     5 人，不补到 6）、15 行铁血（2495412/3222776/3222137，group_id=2）；
     无 7 亿段合成 id、无 user_id=0；fairy_with_friend_info 是扁平对象数组。
  7. 5016.support_available(20) == 2；默认只执行 0=禁用（1/2/3 数量上限
     未证实，契约 §8.2），GF_SUPPORT_LIMIT_STRICT=1 时才硬截断：2 队放行、
     第 3 队进 support_info.dropped；support=0 的关卡忽略；mission 0 的
     5002 静态友军不被误判成支援队；Mission/allyMysideSet 与
     reinforceAllyTeam 不能绕过同一限流；结算清支援账本。
  8. friend_state 容错：损坏的好友记录、跨日保留 praise_counts、发奖失败回滚。
  9. **全程内存**：L1 用内存副本、friend_state 用内存字典、battle_state
     落盘关闭；跑完 restore，不写任何玩家存档/运行时文件。

退出码 0 = 全部通过；1 = 有 FAIL。
"""
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())

import state          # noqa: E402
import handlers as H  # noqa: E402
import gfserver       # noqa: E402  （uid 默认值的唯一事实源）

UID = sys.argv[1] if len(sys.argv) > 1 else gfserver.account_uid()
FAILS = []
PASSES = []

KNOWN_UID = 202572        # 白金：有 Friend/visit / team / fairy 详情
UNKNOWN_UID = 2218812     # 逝若时光：只有 Friend/list 基础字段
SELF_SOCIAL_UID = 2184747  # L1 user_friend_info.f_userid

# 内存替换点（_cleanup 恢复，保证可被 in-process harness 反复调用）
_MEM = {"l1": None, "fs": {}}
_ORIG = {}


def check(name, cond, detail=""):
    if cond:
        PASSES.append(name)
        print("  PASS  %-56s %s" % (name, detail))
    else:
        FAILS.append("%s %s" % (name, detail))
        print("  FAIL  %-56s %s" % (name, detail))


def _mem_state_read():
    """内存版 friend_state 读取：复用 handlers 的纯函数归一（含日切/容错）。"""
    return H._friend_state_normalize(_MEM["fs"], state.now())


def _mem_state_write(st):
    _MEM["fs"] = copy.deepcopy(st)


def _install_memory_state():
    """把 L1 与 friend_state 都换成内存副本，battle 落盘改为 no-op。

    点赞 +10 / 电池 +N / 名片设置只改内存；state.mutate 的 load→fn→save
    仍会改同一个 dict，因此行为与真实落盘路径一致，但不写玩家文件。
    """
    orig = state.load()
    mem = json.loads(json.dumps(orig))
    for it in mem.get("item_with_user_info") or []:
        if str(it.get("item_id")) in ("506", "508"):
            it["number"] = "0"
    _MEM["l1"] = mem
    _MEM["fs"] = {}
    _ORIG["state_load"] = state.load
    _ORIG["state_save"] = state.save
    _ORIG["state_log"] = state.log_note
    _ORIG["handlers_l1"] = H.l1
    _ORIG["fs_read"] = H._friend_state_read
    _ORIG["fs_write"] = H._friend_state_write
    state.load = lambda: _MEM["l1"]
    state.save = lambda d, note="": None
    state.log_note = lambda note: None
    H.l1 = lambda: _MEM["l1"]
    H._friend_state_read = _mem_state_read
    H._friend_state_write = _mem_state_write
    H._cache.clear()


def _restore_memory_state():
    if "state_load" in _ORIG:
        state.load = _ORIG["state_load"]
        state.save = _ORIG["state_save"]
        state.log_note = _ORIG["state_log"]
        H.l1 = _ORIG["handlers_l1"]
        H._friend_state_read = _ORIG["fs_read"]
        H._friend_state_write = _ORIG["fs_write"]
        H._cache.clear()
        _ORIG.clear()


def _item_count(item_id):
    return H._item_num(H.l1(), item_id)


def _set_item(item_id, num):
    """把内存 L1 的某道具持有量设为 num（找不到行且 num>0 时新建）。"""
    def apply(d):
        for it in d.get("item_with_user_info") or []:
            if str(it.get("item_id")) == str(item_id):
                it["number"] = str(int(num))
                return
        if int(num) > 0:
            state.add_item(d, item_id, int(num))
    state.mutate(apply, "friend_audit 设置道具 %s=%d" % (item_id, num))


def _friends():
    return H._friends_load()[0]


def _friend_uids():
    return [int(r.get("uid") or r.get("f_userid") or 0)
            for r in _friends()]


def _run():
    _install_memory_state()
    friend_uids = _friend_uids()

    # ---------------------------------------------------------- 1. Friend/list
    print("\n[Friend/list]")
    rows = H.friend_list(UID, {})["list"]
    check("friend count == 99", len(rows) == 99, "got %d" % len(rows))
    check("friend uid unique", len({r["f_userid"] for r in rows}) == len(rows),
          "unique=%d" % len({r["f_userid"] for r in rows}))
    required = ("f_userid", "name", "lv", "headpic_id", "frame_id",
                "homepage_time", "is_return_user", "dorm_id",
                "last_message_time", "borrow_team_today", "give_team_today",
                "end_time", "notice", "gun_collect", "furniture_collect",
                "gender", "max_dorm", "is_vehicle_visit", "card_id",
                "homebg_id", "intro", "team_info", "fairy_info")
    missing = [k for k in required if not all(k in r for r in rows)]
    check("friend rows have required fields", not missing, "missing=%s" % missing)
    bad_types = [r["f_userid"] for r in rows
                 if not isinstance(r["f_userid"], int)
                 or not isinstance(r["max_dorm"], int)
                 or not isinstance(r["lv"], int)]
    check("friend numeric fields are int", not bad_types,
          "bad=%s" % bad_types[:5])
    detail_rows = [r for r in rows if r.get("detail_known")]
    check("detail_known rows == 5", len(detail_rows) == 5,
          "got %d" % len(detail_rows))
    # PC 官方 Friend/list 的副官有两种落位：69 行 commander_info、30 行顶层
    # adjutant（互斥）。旧实现只透传 commander_info，30 行两个键都没有。
    src_rows = json.load(open(H.FRIENDS_FILE, encoding="utf-8"))
    src_adj = {int(r.get("uid")) for r in src_rows
               if isinstance(r.get("adjutant"), dict)}
    got_adj = {r["f_userid"] for r in rows
               if isinstance(r.get("adjutant"), dict)}
    check("Friend/list carries PC top-level adjutant",
          got_adj == src_adj and len(got_adj) == 30,
          "rows=%d expect=%d" % (len(got_adj), len(src_adj)))
    check("Friend/list adjutant keeps string values",
          all(isinstance(v, str) for r in rows
              if isinstance(r.get("adjutant"), dict)
              for v in r["adjutant"].values()), "")
    check("Friend/list every row has adjutant or commander_info",
          all(r.get("adjutant") or r.get("commander_info") for r in rows),
          "missing=%d" % sum(1 for r in rows if not r.get("adjutant")
                             and not r.get("commander_info")))
    src_end = {int(r.get("uid")): int(r.get("end_time") or 0)
               for r in src_rows}
    end_bad = [r["f_userid"] for r in rows
               if r["end_time"] != src_end.get(r["f_userid"], 0)]
    check("Friend/list end_time matches friends.json", not end_bad,
          "nonzero=%d bad=%s"
          % (sum(1 for r in rows if r["end_time"]), end_bad[:3]))

    # ---------------------------------------------------------- 2. Friend/usercard
    print("\n[Friend/usercard]")
    uc = H.friend_usercard(UID, {"f_userid": KNOWN_UID})
    uc_keys = ("borrow_team_today", "f_userid", "name", "lv", "headpic_id",
               "frame_id", "card_id", "homebg_id", "main_mission_info",
               "gun_collect_info", "furniture_collect_info",
               "fairy_collect_info", "intro", "is_return_user", "medal",
               "medal_with_user", "medal_is_visible", "team_info",
               "sangvis_info", "fairy_info", "dressed", "commander_emoji",
               "gender", "vehicle_id")
    check("usercard has all UserCard keys",
          all(k in uc for k in uc_keys),
          "missing=%s" % [k for k in uc_keys if k not in uc])
    check("usercard known friend non-empty",
          uc["f_userid"] == KNOWN_UID and bool(uc["name"])
          and len(uc["team_info"]) > 0 and len(uc["medal"]) > 0,
          "name=%s teams=%d medals=%d" % (uc["name"], len(uc["team_info"]),
                                          len(uc["medal"])))
    check("usercard doubles are float",
          all(isinstance(uc[k], float) for k in
              ("main_mission_info", "gun_collect_info",
               "furniture_collect_info", "fairy_collect_info")),
          "")
    uc2 = H.friend_usercard(UID, {"f_userid": UNKNOWN_UID})
    # 2026-11-05：99 个好友的支援梯队已从官方客户端 Friend/teamGuns 抓全
    # （.tmp/teamguns_raw.json → tools/merge_teamguns.py），team_info 不再是
    # 补位占位，而是该好友自己的真实行；card_id/intro/medal 仍按「真值缺失」
    # 口径（0/""/[]）。
    check("usercard unknown friend all keys",
          all(k in uc2 for k in uc_keys)
          and uc2["card_id"] == 0 and uc2["intro"] == ""
          and uc2["medal"] == [],
          "card=%s intro=%r teams=%d"
          % (uc2["card_id"], uc2["intro"], len(uc2["team_info"])))
    ph = uc2["team_info"]
    ph2 = H.friend_usercard(UID, {"f_userid": UNKNOWN_UID})["team_info"]
    ph_src = [t for r in src_rows
              if int(r.get("uid") or r.get("f_userid") or 0) == UNKNOWN_UID
              for t in (r.get("teams") or [])]
    check("usercard friend team_info is the friend's real support team",
          len(ph) == len(ph_src) > 0
          and sorted({r["group_id"] for r in ph})
          == sorted({int(t.get("group_id") or 1) for t in ph_src})
          and all(r["id"] == r["gun_with_user_id"] for r in ph)
          and all(r["id"] < 780000000 for r in ph)   # 真实实例 id，不是补位段
          and all(r["user_id"] == UNKNOWN_UID for r in ph)
          and all("is_locked" not in r for r in ph)
          and {(r["gun_id"], r["gun_level"], int(r["skill1"]),
                int(r.get("equip1") or 0)) for r in ph}
          == {(int(t.get("gun_id") or 0), int(t.get("gun_level") or 0),
               int(t.get("skill1") or 0), int(t.get("equip1") or 0))
              for t in ph_src}
          and ph == ph2,
          "rows=%d src=%d" % (len(ph), len(ph_src)))

    # ---------------------------------------------------------- 3. Friend/visit
    print("\n[Friend/visit]")
    visit = H.friend_visit(UID, {"f_userid": KNOWN_UID, "dorm_id": 2})
    furn = visit.get("furniture_list") or []
    fids = {int(r.get("furniture_id") or 0) for r in furn}
    max_dorm = int(visit.get("max_dorm") or 0)
    check("visit furniture non-empty", len(furn) >= 12, "rows=%d" % len(furn))
    check("visit has floor 204 / wall 207", {204, 207} <= fids,
          "ids=%s" % sorted(fids)[:8])
    check("visit furniture rows typed",
          all(isinstance(r.get("dorm"), int) and isinstance(r.get("x"), int)
              and isinstance(r.get("y"), int)
              and isinstance(r.get("furniture_id"), int) for r in furn), "")
    check("visit build_coin_flag == max_dorm",
          visit.get("build_coin_flag") == max_dorm == 8,
          "flag=%s max_dorm=%s" % (visit.get("build_coin_flag"), max_dorm))
    check("visit info required keys",
          all(k in visit["info"] for k in
              ("f_userid", "name", "lv", "praise_num", "is_praise",
               "furniture_collect", "gun_collect", "is_vehicle_visit",
               "headpic_id", "homepage_time")), "")
    # 客户端 RefreshFriendUI 用 info.is_praise 控制 btnPrise 是否显示：
    # 未点赞好友必须先回 True，否则实机没有「点赞」按钮（r30 现象）。
    check("visit exposes like button pre-praise",
          visit["info"]["is_praise"] is True,
          "is_praise=%s" % (visit["info"]["is_praise"],))
    # 自己 506 满 9999 时，好友房 build_coin_flag 也要钳成 0（不能亮假红点）
    _set_item(506, 9999)
    visit_full = H.friend_visit(UID, {"f_userid": KNOWN_UID, "dorm_id": 2})
    check("visit build_coin_flag clamps at 9999",
          visit_full.get("build_coin_flag") == 0
          and visit_full.get("current_build_coin") == 0,
          "flag=%s" % visit_full.get("build_coin_flag"))
    _set_item(506, 0)
    # 自己（社交 id）必须回真实宿舍数据，而不是确定性假布局
    self_rec = H._self_friend_record(H.l1())
    self_uid = int(self_rec["uid"])
    self_visit = H.friend_visit(UID, {"f_userid": self_uid, "dorm_id": 1})
    real_room_rows = [r for r in (H.l1().get("furniture_with_user_info") or [])
                      if isinstance(r, dict) and str(r.get("dorm")) == "1"]
    self_flag = H._bc_collectible(H.l1(), "1")
    check("self visit uses real L1 furniture",
          len(self_visit["furniture_list"]) == len(real_room_rows)
          and len(real_room_rows) > 0,
          "visit=%d l1=%d" % (len(self_visit["furniture_list"]),
                              len(real_room_rows)))
    check("self visit uses own battery container",
          self_visit["build_coin_flag"] == self_flag,
          "flag=%s expect=%s" % (self_visit["build_coin_flag"], self_flag))
    # self 展示队/副官必须来自 L1 user_friend_info.team_info / commander 数据
    fi = H.l1().get("user_friend_info") or {}
    expect_guns = [(int(t.get("gun_id") or 0), int(t.get("skin") or 0))
                   for t in fi.get("team_info") or []
                   if int(t.get("group_id") or 1) == 1]
    got_guns = [(r["gun_id"], r["skin"])
                for r in self_visit["gun_with_user_list"]]
    check("self visit uses L1 team_info guns",
          bool(expect_guns) and got_guns == expect_guns,
          "got=%s expect=%s" % (got_guns[:3], expect_guns[:3]))
    check("self visit has adjutant/commander",
          bool(self_visit["adjutant_list"])
          and bool(self_visit["commander_info"].get("dressed")),
          "adj=%d dressed=%r"
          % (len(self_visit["adjutant_list"]),
             self_visit["commander_info"].get("dressed", "")[:10]))
    # r25 实机 15:24:14：3721504 的 commander_info.adjutant 为空串，
    # LoadVisitor 拿不到 Visitor 而 NRE；必须从 adjutant_multi 补一条。
    v372 = H.friend_visit(UID, {"f_userid": 3721504})
    check("visit derives adjutant from adjutant_multi",
          bool(v372["adjutant_list"])
          and "adjutant" in v372["adjutant_list"][0],
          "adj=%s" % (v372["adjutant_list"][:1],))
    v249 = H.friend_visit(UID, {"f_userid": 2495412})
    check("visit never returns empty adjutant_list",
          bool(v249["adjutant_list"])
          and isinstance(v249["adjutant_list"][0].get("adjutant"), dict),
          "adj=%s" % (v249["adjutant_list"][:1],))
    # 副官必须是好友自己的：2495412 的副官在官方 Friend/list 顶层 adjutant
    # （20065/skin 10203），旧实现 str(dict) 解析失败 + 玩家枪池白名单，把它
    # 换成了玩家自己的 20053/2301；202572 的 commander_info.adjutant 115/3101
    # 同样被白名单换掉。
    v249_adj = v249["adjutant_list"][0].get("adjutant") or {}
    check("visit restores top-level dict adjutant",
          v249_adj.get("gun_id") == 20065 and v249_adj.get("skin") == 10203,
          "adj=%s" % (v249_adj,))
    visit_adj = visit["adjutant_list"][0].get("adjutant") or {}
    check("visit restores commander_info adjutant",
          visit_adj.get("gun_id") == 115 and visit_adj.get("skin") == 3101,
          "adj=%s" % (visit_adj,))
    # is_vehicle_visit=1 但没采到 vehicle_id 的好友：Vehicle/visit 要给默认载具，
    # 且 dorm_id 必须是 Int（契约 §3.1），不能与 Friend/visit 的入口矛盾。
    veh_friend = next((r for r in _friends()
                       if r.get("is_vehicle_visit")
                       and not r.get("vehicle_id")), None)
    if veh_friend:
        vv = H.vehicle_visit(UID, {
            "to_user_id": int(veh_friend["uid"]), "dorm_id": 2})
        vi = vv["vehicle_info"]
        check("vehicle visit default row + int dorm_id",
              isinstance(vi, dict) and vi.get("vehicle_id")
              and isinstance(vv["dorm_id"], int) and vv["dorm_id"] == 2,
              "info=%s dorm=%r" % (type(vi).__name__, vv["dorm_id"]))
    # 实抓请求键是 to_user_id（requests.log:213044/213046）；self 有两辆车
    self_veh = H.vehicle_visit(UID, {"to_user_id": SELF_SOCIAL_UID})
    check("Vehicle/visit accepts real to_user_id key",
          self_veh["user_id"] == SELF_SOCIAL_UID
          and bool(self_veh["user_name"])
          and isinstance(self_veh["vehicle_info"], dict)
          and bool(self_veh["vehicle_info"]),
          "uid=%s name=%r info=%s"
          % (self_veh["user_id"], self_veh["user_name"],
             type(self_veh["vehicle_info"]).__name__))

    # ---------------------------------------------------------- 4. Friend/praise
    print("\n[Friend/praise]")
    pts0 = _item_count(508)
    p1 = H.friend_praise(UID, {"f_userid": KNOWN_UID})
    pts1 = _item_count(508)
    check("praise first succeeds", p1.get("result") is True,
          "reason=%s" % p1.get("reason"))
    check("praise rewards +10 item 508", pts1 - pts0 == 10,
          "%d -> %d" % (pts0, pts1))
    check("praise package id == 508",
          (p1.get("package") or {}).get("id") == 508, str(p1.get("package")))
    p2 = H.friend_praise(UID, {"f_userid": KNOWN_UID})
    check("praise second same-day rejected",
          p2.get("result") is False and p2.get("reason") == "again"
          and p2.get("is_praise") is True, str(p2.get("reason")))
    check("praise second grants nothing", _item_count(508) == pts1,
          "points=%d" % _item_count(508))
    unknown = H.friend_praise(UID, {"f_userid": 999999999})
    check("praise unknown friend rejected",
          unknown.get("result") is False
          and unknown.get("reason") == "unknown"
          and _item_count(508) == pts1, str(unknown.get("reason")))
    visit2 = H.friend_visit(UID, {"f_userid": KNOWN_UID})
    # 客户端 RefreshFriendUI 0x2a3fb10-0x2a3fc04 用 info.is_praise 控制
    # btnPrise.SetActive(is_praise != 0)/btnLeaveMessage.SetActive(!is_praise)：
    # is_praise = 「今天还能点赞」。已点赞后必须为 False（按钮消失）。
    check("visit reflects praised-today state",
          visit2["info"]["is_praise"] is False
          and visit2["info"]["praise_num"] == 1
          and visit2.get("build_coin_flag") == max_dorm,
          "is_praise=%s praise_num=%s"
          % (visit2["info"]["is_praise"], visit2["info"]["praise_num"]))

    other_uids = [u for u in friend_uids if u and u != KNOWN_UID]
    praises = 0
    for u in other_uids[:12]:
        if H.friend_praise(UID, {"f_userid": u}).get("result"):
            praises += 1
    total_praise = H._friend_state_flags(KNOWN_UID)["praise_total"]
    check("praise daily cap == 10", total_praise == 10,
          "successes_total=%d (first + %d more)"
          % (total_praise, praises))
    capped = H.friend_praise(UID, {"f_userid": other_uids[12]})
    check("praise 11th friend rejected as daily limit",
          capped.get("result") is False
          and capped.get("reason") == "daily_limit",
          str(capped.get("reason")))

    # ---------------------------------------------------------- 5. 好友电池
    print("\n[Dorm/get_build_coin 好友分支]")
    own = H.l1()
    own_room = own.get(H.DORM_CUR_ROOM_KEY)
    own_container = json.dumps(own.get("dorm_build_coin") or {},
                               sort_keys=True)
    bat0 = _item_count(506)
    b1 = H.dorm_get_build_coin(UID, {"v_user_id": KNOWN_UID, "dorm_id": 3})
    bat1 = _item_count(506)
    check("battery amount == friend max_dorm", b1.get("build_coin") == max_dorm,
          "build_coin=%s max_dorm=%s" % (b1.get("build_coin"), max_dorm))
    check("battery adds item 506", bat1 - bat0 == max_dorm,
          "%d -> %d" % (bat0, bat1))
    check("battery result true", b1.get("result") is True, "")
    b2 = H.dorm_get_build_coin(UID, {"v_user_id": KNOWN_UID, "dorm_id": 3})
    check("battery second same-day rejected",
          b2.get("result") is False and b2.get("reason") == "again"
          and b2.get("build_coin") == 0, str(b2.get("reason")))
    check("battery second adds nothing", _item_count(506) == bat1,
          "batteries=%d" % _item_count(506))
    own_after = H.l1()
    check("battery does not touch own container",
          own_after.get(H.DORM_CUR_ROOM_KEY) == own_room
          and json.dumps(own_after.get("dorm_build_coin") or {},
                         sort_keys=True) == own_container,
          "room=%s" % own_after.get(H.DORM_CUR_ROOM_KEY))

    # 卡 9999：reason=cap、不消耗当日次数；降耗后可重试
    cap_uid = other_uids[20]
    cap_friend = H._friend_by_uid(cap_uid)
    cap_amount = int(cap_friend.get("max_dorm") or 0)
    total_before_cap = H._friend_state_flags(cap_uid)["battery_total"]
    _set_item(506, 9999)
    bcap = H.dorm_get_build_coin(UID, {"v_user_id": cap_uid})
    flags_cap = H._friend_state_flags(cap_uid)
    check("battery at 9999 returns cap without consuming",
          bcap.get("result") is False and bcap.get("reason") == "cap"
          and flags_cap["battery"] is False
          and flags_cap["battery_total"] == total_before_cap,
          "reason=%s flags=%s total=%s"
          % (bcap.get("reason"), flags_cap["battery"],
             flags_cap["battery_total"]))
    _set_item(506, 0)
    bretry = H.dorm_get_build_coin(UID, {"v_user_id": cap_uid})
    check("battery retry after cap succeeds",
          bretry.get("result") is True
          and bretry.get("build_coin") == cap_amount,
          "build_coin=%s expect=%s" % (bretry.get("build_coin"), cap_amount))

    used = {KNOWN_UID, cap_uid}
    bats = 0
    for u in other_uids:
        if u in used:
            continue
        if H.dorm_get_build_coin(UID, {"v_user_id": u}).get("result"):
            bats += 1
        if H._friend_state_flags(KNOWN_UID)["battery_total"] >= 10:
            break
    bat_total = H._friend_state_flags(KNOWN_UID)["battery_total"]
    check("battery daily cap == 10", bat_total == 10,
          "successes_total=%d (first + cap retry + %d more)"
          % (bat_total, bats))
    rest = [u for u in other_uids if u not in used][-1]
    bcap2 = H.dorm_get_build_coin(UID, {"v_user_id": rest})
    check("battery 11th friend rejected as daily limit",
          bcap2.get("result") is False and bcap2.get("reason") == "daily_limit",
          str(bcap2.get("reason")))

    # 自己社交 id 走 own 分支（不能被误判成好友 unknown）
    own_social = H.dorm_get_build_coin(
        UID, {"v_user_id": SELF_SOCIAL_UID, "dorm_id": 1})
    check("self social id uses own battery branch",
          own_social.get("reason") != "unknown"
          and "is_friend" not in own_social,
          "keys=%s" % sorted(own_social.keys())[:6])

    # ---------------------------------------------------------- 6. teamGuns
    print("\n[Friend/teamGuns]")
    tg = H.friend_team_guns(UID, {})
    gun_rows = tg["gun_with_friend"]["guns_with_friend_available"]
    sang_rows = tg["gun_with_friend"]["sangvis_with_friend_available"]
    groups = {}
    for r in gun_rows:
        groups.setdefault((r["user_id"], r["group_id"]), []).append(r)
    sang_groups = {}
    for r in sang_rows:
        sang_groups.setdefault((r["user_id"], r["group_id"]), []).append(r)

    # 期望值直接从 friends.json 的真实 teams / sangvis_info 算，不做补齐。
    # 2026-11-05 抓包定案：16 个好友同时有 group_id=2 的夜战枪队和铁血队，
    # 枪行与 sangvis 行是两条互不排斥的通道，因此这里不再对 gid==2 跳过。
    expected_gun, expected_sang = {}, {}
    for fr in _friends():
        fuid = int(fr.get("uid") or fr.get("f_userid") or 0)
        sang = [s for s in (fr.get("sangvis_info") or [])
                if isinstance(s, dict)
                and int(s.get("sangvis_id") or 0) > 0]
        if sang:
            expected_sang[fuid] = len(sang)
        for gid in (1, 2):
            n = len([t for t in (fr.get("teams") or [])
                     if isinstance(t, dict)
                     and int(t.get("group_id") or 1) == gid
                     and int(t.get("gun_id") or 0) > 0])
            if n:
                expected_gun[(fuid, gid)] = n
    got_gun = {k: len(v) for k, v in groups.items()}
    got_sang = {}
    for (sang_uid, _gid), rows in sang_groups.items():
        got_sang[sang_uid] = got_sang.get(sang_uid, 0) + len(rows)
    # r31：真实行必须原样保留；缺的槽位由补位行（7.8 亿段 id）填满
    # location 1..5。客户端 DeploymentUIFriendItem.InitFriend 固定循环
    # i=1..5 调 BaseTeam.get_Item(i) 且无 Count 守卫（运行时反汇编
    # 0x2520954/0x2520958），空队会抛 KeyNotFoundException → 整行空白。
    real_gun = {}
    for r in gun_rows:
        if int(r["id"]) < 780000000:
            k = (r["user_id"], r["group_id"])
            real_gun[k] = real_gun.get(k, 0) + 1
    check("teamGuns keeps every real friends.json gun row",
          real_gun == expected_gun,
          "got=%s expected=%s"
          % (sorted(real_gun.items()), sorted(expected_gun.items())))
    slot_bad = [(k, sorted(int(r.get("location") or 0) for r in v))
                for k, v in groups.items()
                if sorted(int(r.get("location") or 0) for r in v)
                != [1, 2, 3, 4, 5]]
    check("teamGuns fills location 1..5 in every gun team",
          not slot_bad, "bad=%s" % slot_bad[:6])
    no_team = [u for u in friend_uids
               if (u, 1) not in groups and (u, 1) not in sang_groups]
    check("teamGuns gives every friend a group-1 team (gun or sangvis)",
          not no_team, "missing=%s" % no_team[:6])
    # 有真实 group1 铁血行的好友不能再下发 group1 枪行：客户端 InitFriend
    # 的铁血分支会用 sangvis 行把 Friend+0x68 建成 SangvisTeam，补出来的
    # 7.8 亿段假枪会顶掉真实铁血队（部署时又改发 friend_gunids）。
    fake_day = [r for r in gun_rows
                if int(r["id"]) >= 780000000
                and int(r.get("group_id") or 0) == 1]
    check("teamGuns has no synthetic group-1 gun rows", not fake_day,
          "bad=%d sample=%s" % (len(fake_day),
                                [(r["user_id"], r["id"]) for r in fake_day[:4]]))
    # 铁血行的 group_id 按源行透传（官方 2026-11-05 抓包里 191 行 g1、185 行 g2），
    # 因此按 (uid, group_id) 逐桶比对，而不是一律要求 gid==2。
    expected_sang_groups = {}
    for r in src_rows:
        u = int(r.get("uid") or r.get("f_userid") or 0)
        for s in (r.get("sangvis_info") or []):
            if int(s.get("sangvis_id") or 0) > 0:
                k = (u, int(s.get("group_id") or 2))
                expected_sang_groups[k] = expected_sang_groups.get(k, 0) + 1
    got_sang_groups = {k: len(v) for k, v in sang_groups.items()}
    check("teamGuns sangvis rows match friends.json exactly",
          got_sang_groups == expected_sang_groups and got_sang == expected_sang,
          "groups got=%s expected=%s"
          % (sorted(got_sang_groups.items())[:4],
             sorted(expected_sang_groups.items())[:4]))
    fill_bad = [r for r in gun_rows
                if int(r["id"]) >= 780000000
                and not 1 <= int(r.get("location") or 0) <= 5]
    check("teamGuns fill rows only occupy slots 1..5", not fill_bad,
          "bad=%d gun=%d sang=%d" % (len(fill_bad), len(gun_rows),
                                     len(sang_rows)))
    check("teamGuns has no user_id 0",
          all(r["user_id"] != 0 for r in gun_rows + sang_rows), "")
    check("teamGuns rows all match Friend/list uids",
          all(r["user_id"] in set(friend_uids)
              for r in gun_rows + sang_rows), "")
    check("teamGuns numeric fields are int",
          all(isinstance(r[k], int) for r in gun_rows
              for k in ("user_id", "group_id", "gun_id", "id"))
          and all(isinstance(r[k], int) for r in sang_rows
                  for k in ("user_id", "group_id", "sangvis_id", "id")), "")
    check("teamGuns real gun rows omit synthetic-only keys",
          all("is_locked" not in r and "can_click" not in r
              and "team_id" not in r for r in gun_rows), "")
    check("teamGuns sangvis ids are real",
          all(r["sangvis_id"] > 0 for r in sang_rows), "")
    check("teamGuns emits no non-contract preset alias",
          "ally_teams" not in tg, "keys=%s" % sorted(tg))
    fi = H.l1().get("user_friend_info") or {}
    check("teamGuns borrow_team_today comes from L1",
          tg["borrow_team_today"] == int(fi.get("borrow_team_today") or 0),
          "got=%s l1=%r" % (tg["borrow_team_today"],
                            fi.get("borrow_team_today")))
    # r25 实机 15:30:57 InvalidCastException：Gun..ctor 对这 7 个字段走
    # op_Explicit(string)+Convert.ToInt32，必须发字符串（发 number 会炸）。
    stat_keys = ("pow", "hit", "dodge", "rate", "number", "skill1", "skill2")
    check("gun stat fields are numeric strings",
          all(isinstance(r[k], str) and r[k].isdigit()
              for r in gun_rows for k in stat_keys),
          "sample=%s" % {k: gun_rows[0].get(k) for k in stat_keys})
    check("usercard team_info also uses string stats",
          all(isinstance(r[k], str) for r in uc["team_info"]
              for k in stat_keys), "")
    check("sangvis skill fields are numeric strings",
          all(isinstance(r[k], str) and r[k].isdigit()
              for r in sang_rows
              for k in ("skill1", "skill2", "skill3", "skill_advance")), "")
    check("friend_team_effect_arr is an object",
          isinstance(tg["gun_with_friend"]["friend_team_effect_arr"], dict),
          type(tg["gun_with_friend"]["friend_team_effect_arr"]).__name__)

    # ------------------------------------------------ 6b. reinforceFriendTeam
    # 客户端 InitFriend 把 Friend+0x60 建成 SangvisTeam 后，RequestReinforce
    # 会发 friend_sangvisids（0x281e614-0x281e634）；服务端必须回根键
    # sangvises/sangvis_chips 且不能带 guns。这里直接调落点 handler
    # （mission_reinforce_friend_team），不是 helper —— 只改 helper、handler
    # 仍走 group_id==1 的枪队分支时，helper 单测照样会 PASS，gate 就漏了。
    print("\n[Mission/reinforceFriendTeam]")

    def _src_sangvis(uid, group=None):
        for fr in src_rows:
            if int(fr.get("uid") or fr.get("f_userid") or 0) != uid:
                continue
            return [s for s in (fr.get("sangvis_info") or [])
                    if isinstance(s, dict)
                    and int(s.get("sangvis_id") or 0) > 0
                    and (group is None
                         or int(s.get("group_id") or 2) == group)]
        return []

    def _reinforce(fuid, group, **extra):
        req = {"spot_id": 260, "friend_team_id": -fuid, "group_id": group}
        req.update(extra)
        fi0 = H.l1().get("user_friend_info") or {}
        before = int(fi0.get("borrow_team_today") or 0)
        resp = H.mission_reinforce_friend_team(UID, req)
        fi1 = H.l1().get("user_friend_info") or {}
        after = int(fi1.get("borrow_team_today") or 0)
        return resp, before, after

    # 可被 in-process harness 反复调用：清掉上一轮留下的增援去重账本和
    # 内存 L1 计数。否则第二轮会命中 _bump_borrow_team_today 的 dedupe /
    # 20 次上限，下面的 borrow+1 断言会误报（只改内存副本，不写盘）。
    H._BATTLE["borrowed_friend_teams"] = []
    _fi_mem = H.l1().setdefault("user_friend_info", {})
    _fi_mem["borrow_team_today"] = "0"
    _fi_mem.pop("borrow_team_date", None)

    src_1628281 = _src_sangvis(1628281, 1)
    ids_1628281 = [int(s["id"]) for s in src_1628281]
    chips_1628281 = sum(len(s.get("sangvis_chips") or [])
                        for s in src_1628281)
    resp_1628281, before, after = _reinforce(
        1628281, 1, friend_sangvisids=ids_1628281)
    check("reinforce 1628281 sangvises match request ids",
          "guns" not in resp_1628281
          and set(resp_1628281.get("sangvises") or {})
          == {str(i) for i in ids_1628281},
          "ids=%s got=%d guns=%s"
          % (len(ids_1628281),
             len(resp_1628281.get("sangvises") or {}),
             "guns" in resp_1628281))
    check("reinforce 1628281 carries source chips",
          len(resp_1628281.get("sangvis_chips") or []) == chips_1628281 == 2,
          "chips=%d src=%d"
          % (len(resp_1628281.get("sangvis_chips") or []), chips_1628281))
    check("reinforce 1628281 has no synthetic rows and bumps borrow",
          all(int(k) < 780000000
              for k in (resp_1628281.get("sangvises") or {}))
          and after == before + 1,
          "before=%d after=%d" % (before, after))

    src_4056640 = _src_sangvis(4056640, 1)
    ids_4056640 = [int(s["id"]) for s in src_4056640]
    chips_4056640 = sum(len(s.get("sangvis_chips") or [])
                        for s in src_4056640)
    resp_4056640, _, _ = _reinforce(
        4056640, 1, friend_sangvisids=ids_4056640)
    check("reinforce 4056640 returns its 6 real rows, no guns",
          "guns" not in resp_4056640
          and set(resp_4056640.get("sangvises") or {})
          == {str(i) for i in ids_4056640}
          and len(resp_4056640.get("sangvis_chips") or []) == chips_4056640,
          "ids=%s chips=%d guns=%s"
          % (len(ids_4056640),
             len(resp_4056640.get("sangvis_chips") or []),
             "guns" in resp_4056640))

    # stale id + 该组没有真实铁血行（4056640 无 group2）：按方案回空，不补
    # 假枪。客户端 RequestReinforceHandle 的 Contains("sangvises") 不命中时
    # 跳到 0x2267268，不重建 Team，Friend+0x60 保留 InitFriend 已选好的队
    # （store 只在 0x2266da4，位于 Contains 命中分支）。
    resp_empty, b_empty, a_empty = _reinforce(
        4056640, 2, friend_sangvisids=[999999999])
    check("reinforce stale/missing group returns no fake rows",
          "guns" not in resp_empty
          and not resp_empty.get("sangvises")
          and not resp_empty.get("sangvis_chips"),
          "keys=%s" % sorted(k for k in resp_empty
                             if k != "ally_instance_info"))
    # 没有支援队上场就不能记一次借用（旧实现无条件 +1，无效请求也进账）。
    # 先清去重账本，否则同一 ftid 的第二次调用会命中 dedupe 而让断言空转。
    H._BATTLE["borrowed_friend_teams"] = []
    _, b_none, a_none = _reinforce(
        4056640, 2, friend_sangvisids=[999999999])
    check("reinforce empty match does not bump borrow",
          a_none == b_none, "before=%d after=%d" % (b_none, a_none))

    # 跨 group 混行（2026-11-05 独立验收发现的阻断项）：同一个铁血实例在昼/夜
    # 两组各有一行且 id 相同（496654 等 21 个好友、69 个重复 id），只按 id 建
    # 索引会让 group=1 的请求取到 group=2 的行；location 撞车后客户端
    # SangvisTeam::AddSangvisGun 会把重复成员丢掉（0x28a8664 LogError → return）。
    for gid in (1, 2):
        src_g = _src_sangvis(496654, gid)
        ids_g = [int(s["id"]) for s in src_g]
        resp_g, _, _ = _reinforce(496654, gid, friend_sangvisids=ids_g)
        got = list((resp_g.get("sangvises") or {}).values())
        locs = [int(r.get("location") or 0) for r in got]
        check("reinforce 496654 group%d keeps its own rows, unique locations"
              % gid,
              len(got) == len(ids_g)
              and all(int(r.get("group_id") or 0) == gid for r in got)
              and len(set(locs)) == len(locs)
              and "guns" not in resp_g,
              "want=%d got=%d groups=%s locs=%s"
              % (len(ids_g), len(got),
                 sorted({int(r.get("group_id") or 0) for r in got}), locs))

    # 旧枪队路径不能回归：真实 friend_gunids 仍回 5 条真实枪行。
    gun_ids_202572 = [126856415, 1639741, 91964418, 126122145, 126884406]
    resp_guns, _, _ = _reinforce(
        202572, 1, friend_gunids=gun_ids_202572)
    check("reinforce gun 202572 still returns 5 real guns",
          [r["id"] for r in (resp_guns.get("guns") or [])] == gun_ids_202572
          and "sangvises" not in resp_guns,
          "guns=%s" % [r["id"] for r in (resp_guns.get("guns") or [])])

    # 兜底枪队路径也不能出 1 级：4056640 是纯铁血好友（0 条真实枪行），
    # 若客户端仍发 friend_gunids，补位行按 min_level=2 借池，不得带
    # gun_level=1（用户反馈的「部分是一级」）。
    resp_fallback, _, _ = _reinforce(
        4056640, 1, friend_gunids=[780000000 + 4056640 * 10 + i
                                   for i in range(5)])
    fb_rows = resp_fallback.get("guns") or []
    check("reinforce gun fallback never carries gun_level 1",
          len(fb_rows) == 5
          and all(int(r.get("gun_level") or 0) != 1 for r in fb_rows),
          "rows=%d levels=%s"
          % (len(fb_rows), [r.get("gun_level") for r in fb_rows]))

    # fairy_with_friend_info 必须是扁平对象数组（客户端逐元素读 group_id）
    fw = tg.get("fairy_with_friend_info") or {}
    ok_fw = isinstance(fw, dict) and len(fw) == 99 and all(
        isinstance(v, list) and
        all(isinstance(f, dict) and isinstance(f.get("group_id"), int)
            for f in v)
        for v in fw.values())
    check("fairy_with_friend_info is flat object list", ok_fw,
          "friends=%d sample=%s" % (len(fw), type(
              next(iter(fw.values()), None)).__name__))
    check("known friend has 2 fairy rows",
          len(fw.get(str(KNOWN_UID)) or []) == 2,
          "rows=%d" % len(fw.get(str(KNOWN_UID)) or []))

    # 有 sangvis_info 的好友：teamGuns / usercard / Friend/list 都发真实铁血行。
    # 2026-11-05 抓全官方支援梯队后，带铁血队的好友从 3 个变成 55 个，行数
    # 直接对齐 friends.json（最长 14 行），不再硬编码 3 个 uid。
    expected_sang_map = {}
    for r in src_rows:
        n = len([s for s in (r.get("sangvis_info") or [])
                 if int(s.get("sangvis_id") or 0) > 0])
        if n:
            expected_sang_map[int(r.get("uid") or r.get("f_userid") or 0)] = n
    check("sangvis_with_friend_available covers every friend with one",
          got_sang == expected_sang_map,
          "got=%s expected=%s" % (len(got_sang), len(expected_sang_map)))
    uc_sang = H.friend_usercard(UID, {"f_userid": 3222776})
    sang_3222776 = len([s for r in src_rows
                        if int(r.get("uid") or 0) == 3222776
                        for s in (r.get("sangvis_info") or [])
                        if int(s.get("sangvis_id") or 0) > 0])
    check("usercard 3222776 sangvis_info == friends.json rows",
          len(uc_sang["sangvis_info"]) == sang_3222776 > 0
          and all(r["user_id"] == 3222776 and r["group_id"] == 2
                  and r["sangvis_id"] > 0 for r in uc_sang["sangvis_info"]),
          "rows=%d src=%d" % (len(uc_sang["sangvis_info"]), sang_3222776))
    fl_sang = next(r for r in H.friend_list(UID, {})["list"]
                   if r["f_userid"] == 3222776)
    check("Friend/list 3222776 sangvis_info == friends.json rows",
          len(fl_sang["sangvis_info"]) == sang_3222776,
          "rows=%d src=%d" % (len(fl_sang["sangvis_info"]), sang_3222776))
    check("usercard 202572 team_info == 10 real rows",
          len(uc["team_info"]) == 10
          and all("is_locked" not in r for r in uc["team_info"]),
          "rows=%d" % len(uc["team_info"]))

    # ---------------------------------------------------------- 7. 支援梯队
    print("\n[Mission 支援梯队]")
    print("  NOTE  好友支援队 ally_team_id 的真实形态未抓包；测试用「非 5061」"
          "的好友 uid，另用 5061 预设 id 验证分类。")
    limit20 = H._mission_support_available(20)
    check("5016.support_available(20) == 2", limit20 == 2, "got %s" % limit20)
    check("support limit default is lenient (1/2/3 unconfirmed)",
          H.SUPPORT_LIMIT_STRICT is False,
          "strict=%s" % H.SUPPORT_LIMIT_STRICT)
    check("ally id classification prefers friend uid over 5061",
          H._is_support_ally_id(KNOWN_UID)
          and not H._is_support_ally_id(1),
          "friend=%s preset1=%s"
          % (H._is_support_ally_id(KNOWN_UID),
             H._is_support_ally_id(1)))
    # mission 0 的 5002 静态友军（92007/92011-92014）不在 5061；旧实现把它们
    # 当支援队，在 support_available=0 时丢掉落位并回 support_disabled。
    static0 = H._static_ally_spots(0, [])
    static0_bad = [a for a in static0
                   if H._is_support_ally_id(a["ally_team_id"], 0)]
    check("mission0 static ally ids are not support teams",
          bool(static0) and not static0_bad,
          "rows=%d support=%s"
          % (len(static0), [a["ally_team_id"] for a in static0_bad[:5]]))
    kept0, dropped0, _ids0 = H._split_support_spots(0, static0, 0)
    check("mission0 static allies survive support_available=0",
          len(kept0) == len(static0) and not dropped0,
          "kept=%d dropped=%d" % (len(kept0), len(dropped0)))
    sids = [int(s[0]) for s in H._map_spots(20)]
    # battle_state 落盘在审计里关闭（只改内存 _BATTLE），不写运行时文件
    old_save_battle = H._save_battle_state
    H._save_battle_state = lambda: None
    battle_snapshot = dict(H._BATTLE)
    last_result_snapshot = dict(H._LAST_MISSION_RESULT)
    try:
        req2 = {"mission_id": 20,
                "spots": [{"spot_id": sids[0], "team_id": 1}],
                "ally_spots": [{"spot_id": sids[1], "ally_team_id": KNOWN_UID},
                               {"spot_id": sids[2],
                                "ally_team_id": other_uids[0]}]}
        req3 = dict(req2)
        req3["ally_spots"] = list(req2["ally_spots"]) + [
            {"spot_id": sids[3], "ally_team_id": other_uids[1]}]

        # 默认（GF_SUPPORT_LIMIT_STRICT 未设）= 只执行 0=禁用；1/2/3 的
        # 数量上限语义未证实（契约 §8.2），不能硬截断。
        out_loose = H.mission_start(UID, req3)
        ally_loose = [r for r in out_loose["spot_act_info"]
                      if r.get("ally_instance_ids")]
        info_loose = out_loose.get("support_info") or {}
        check("mission20 default keeps 3 support teams (no unconfirmed cap)",
              len(ally_loose) == 3 and info_loose.get("limit") == 2
              and len(info_loose.get("accepted") or []) == 3
              and not info_loose.get("dropped")
              and out_loose.get("result") is True
              and not out_loose.get("error"),
              "rows=%d info=%s" % (len(ally_loose), info_loose))

        # 对照模式（GF_SUPPORT_LIMIT_STRICT=1）：把 1/2/3 当硬上限。
        old_strict = H.SUPPORT_LIMIT_STRICT
        H.SUPPORT_LIMIT_STRICT = True
        try:
            out = H.mission_start(UID, req2)
            ally_rows = [r for r in out["spot_act_info"]
                         if r.get("ally_instance_ids")]
            info = out.get("support_info") or {}
            check("mission20 strict accepts 2 support teams",
                  len(ally_rows) == 2 and info.get("limit") == 2
                  and len(info.get("accepted") or []) == 2
                  and not info.get("dropped") and info.get("ok") is True
                  and out.get("result") is True and not out.get("error"),
                  "rows=%d info=%s" % (len(ally_rows), info))
            out3 = H.mission_start(UID, req3)
            ally3 = [r for r in out3["spot_act_info"]
                     if r.get("ally_instance_ids")]
            info3 = out3.get("support_info") or {}
            check("mission20 strict 3rd support team reported as dropped",
                  len(ally3) == 2
                  and info3.get("accepted") and info3.get("dropped")
                  and len(info3["accepted"]) == 2
                  and len(info3["dropped"]) == 1
                  and info3.get("ok") is False
                  and info3.get("reason") == "support_limit"
                  and out3.get("result") is False
                  and out3.get("error") == "support_limit",
                  "rows=%d info=%s" % (len(ally3), info3))
            # 战斗中追加支援同样受支持上限限制
            rej = H.dispatch("Mission/reinforceAllyTeam", UID, {
                "ally_team_id": other_uids[2], "spot_id": sids[4]})
            check("reinforceAllyTeam obeys strict support limit",
                  rej.get("result") is False
                  and rej.get("reason") == "support_limit",
                  str(rej.get("reason")))
        finally:
            H.SUPPORT_LIMIT_STRICT = old_strict

        # 结算/撤退必须清支援账本：下一局部署阶段的 allyMysideSet 不能沿用
        # 上一局的 support_limit/support_team_ids。
        H._finish_battle(20)
        check("finish_battle clears support bookkeeping",
              H._BATTLE.get("support_limit") == -1
              and not H._BATTLE.get("support_team_ids")
              and H._BATTLE.get("support_result") == {},
              "limit=%r teams=%r result=%r"
              % (H._BATTLE.get("support_limit"),
                 H._BATTLE.get("support_team_ids"),
                 H._BATTLE.get("support_result")))
        # 新一次部署（combinationInfo）也不能带上一局的支援账本
        H._BATTLE["support_limit"] = 2
        H._BATTLE["support_team_ids"] = [KNOWN_UID]
        H._BATTLE["support_result"] = {"limit": 2}
        H.mission_combination_info(UID, {"mission_id": 20})
        check("combinationInfo clears stale support bookkeeping",
              H._BATTLE.get("support_limit") == -1
              and not H._BATTLE.get("support_team_ids")
              and H._BATTLE.get("support_result") == {},
              "limit=%r teams=%r result=%r"
              % (H._BATTLE.get("support_limit"),
                 H._BATTLE.get("support_team_ids"),
                 H._BATTLE.get("support_result")))

        # support_available == 0 的关：优先 10026（白天图），失效再扫表
        mid0 = None
        if H._mission_support_available(10026) == 0 and H._map_spots(10026):
            mid0 = 10026
        else:
            for key, r in H._mission_index().items():
                try:
                    if int(r.get("support_available") or 0) != 0:
                        continue
                    m = int(r.get("id") or 0)
                    if m and H._mission_special_type(m) == 0 and H._map_spots(m):
                        mid0 = m
                        break
                except (TypeError, ValueError):
                    continue
        check("found a support_available=0 mission", mid0 is not None,
              "mid=%s" % mid0)
        if mid0:
            sp0 = [int(s[0]) for s in H._map_spots(mid0)]
            out0 = H.mission_start(UID, {
                "mission_id": mid0,
                "spots": [{"spot_id": sp0[0], "team_id": 1}],
                "ally_spots": [{"spot_id": sp0[1],
                                "ally_team_id": KNOWN_UID}]})
            ignored = not any(r.get("ally_instance_ids")
                              for r in out0["spot_act_info"])
            info0 = out0.get("support_info") or {}
            check("support_available=0 ignores support placement", ignored,
                  "mid=%s info=%s" % (mid0, info0))
            check("support_available=0 reports dropped team",
                  info0.get("limit") == 0
                  and not info0.get("accepted")
                  and info0.get("dropped") == [KNOWN_UID]
                  and info0.get("ok") is False
                  and info0.get("reason") == "support_disabled"
                  and out0.get("result") is False
                  and out0.get("error") == "support_disabled",
                  str(info0))
            rej0 = H.dispatch("Mission/allyMysideSet", UID, {
                "ally_team_id": KNOWN_UID, "spot_id": sp0[2]})
            check("allyMysideSet rejects support on disabled mission",
                  rej0.get("result") is False
                  and rej0.get("reason") == "support_disabled",
                  str(rej0.get("reason")))
            # 5061 预设友军不受 support 限流影响
            preset = H._preset_ally_team_ids(mid0)
            if preset:
                okpreset = H.dispatch("Mission/allyMysideSet", UID, {
                    "ally_team_id": preset[0], "spot_id": sp0[3]})
                check("allyMysideSet still allows 5061 preset ally",
                      okpreset.get("result") is not False,
                      "preset=%s reason=%s"
                      % (preset[0], okpreset.get("reason")))

        # mission 0 的 92007 等静态友军：support_available(0)=0 也不能拒绝。
        if static0:
            H._BATTLE["deploy_mission_id"] = 0
            H._BATTLE["mission_id"] = 0
            H._BATTLE["support_limit"] = -1
            a0 = static0[0]
            okstatic = H.dispatch("Mission/allyMysideSet", UID, {
                "ally_team_id": a0["ally_team_id"],
                "spot_id": a0["spot_id"]})
            check("allyMysideSet accepts mission0 static ally",
                  okstatic.get("result") is not False,
                  "atid=%s reason=%s"
                  % (a0["ally_team_id"], okstatic.get("reason")))
    finally:
        H._BATTLE.clear()
        H._BATTLE.update(battle_snapshot)
        H._LAST_MISSION_RESULT.clear()
        H._LAST_MISSION_RESULT.update(last_result_snapshot)
        H._save_battle_state = old_save_battle

    # ---------------------------------------------------------- 8. 状态容错
    print("\n[friend_state 容错]")
    today = H._bj_day_start(H.state.now())
    _MEM["fs"] = {"day_start": today,
                  "friends": {str(KNOWN_UID): 1},
                  "praise_total": 0, "battery_total": 0,
                  "praise_counts": {}}
    try:
        bad_flags = H._friend_state_flags(KNOWN_UID)
        check("corrupt friend record is tolerated",
              bad_flags["praise"] is False and bad_flags["battery"] is False,
              str(bad_flags))
    except Exception as exc:  # noqa: BLE001
        check("corrupt friend record is tolerated", False, repr(exc))
    _MEM["fs"] = {"day_start": today - 86400, "friends": {},
                  "praise_counts": {str(KNOWN_UID): 7}}
    rolled = H._friend_state_flags(KNOWN_UID)
    check("praise_counts survives day rollover",
          rolled["praise_num"] == 7 and rolled["praise_total"] == 0,
          str(rolled))
    _MEM["fs"] = {}

    # 发奖失败必须回滚领取标记（先意图后发奖）
    old_add_item = H.state.add_item

    def _boom(*_a, **_k):
        raise RuntimeError("audit boom")
    H.state.add_item = _boom
    try:
        H._friend_claim(UID, KNOWN_UID, "praise")
        raised = False
    except RuntimeError:
        raised = True
    finally:
        H.state.add_item = old_add_item
    after = H._friend_state_flags(KNOWN_UID)
    check("claim rolls back when grant fails",
          raised and after["praise"] is False and after["praise_total"] == 0,
          "raised=%s flags=%s" % (raised, after))

    # ---------------------------------------------------------- 汇总
    print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
    if FAILS:
        for f in FAILS:
            print("  FAIL: %s" % f)
        return 1
    return 0


def main():
    """运行全部检查；无论成功/异常都恢复被 monkeypatch 的 L1/state 函数。"""
    try:
        return _run()
    finally:
        _cleanup()


def _cleanup():
    _restore_memory_state()


if __name__ == "__main__":
    try:
        code = main()
    finally:
        _cleanup()
    sys.exit(code)
