"""生涯进度验收脚本（不启动服务端，直接调 handler 函数）。

用法（任意 CWD）:
    python tools/career_audit.py [uid]

做四件事：
  1. index_quest(uid, {})  断言 career 同时含 5167 的 435 个任务 id 键与
     218 个 type 键（键语义未定，两套都下发）、值全是十进制字符串；
     career_quest_grade 非空且覆盖 5169 的全部分组；daily 的
     daily_quest_pool 是 5188 全池（21 个），daily_quest_list 恰好 8 条
     （⊆ 池、无重复），refresh_count 与列表等长；weekly 的列表字段是真实
     id 逗号串（空串会让客户端 get_DailyArr 抛 FormatException）。
  2. home(uid, {})         断言 weekly 不是 {}、是 WeeklyQuestOverallInfo
     行（id/user_id/refresh_count/weekly_quest_list/accomplish_quest_list/
     locked_quest_list/end_time/weekly_accumulation/progress）；
     career_quest_grade = {"<分组id>": "<当前档位id>"}（官方样本同形）。
  3. index_list_todo(uid, {}) 断言 career_quest_grade 数组元素键齐全。
  4. QuickGetQuestsResourceInMails：取一个已达标且未领的生涯任务，真发一封
     奖励邮件；断言响应含 Quest/career_mail_ids，再调一次断言幂等（返回 []）。

注意：第 4 步会写 content/player/mail.json 与 data/career_claim_ledger.json，
这是领奖端点的正常副作用（第二次起幂等）。只想跑只读断言时设
GF_AUDIT_SKIP_CLAIM=1。
"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())

import gfserver  # noqa: E402  （uid 默认值的唯一事实源）
import handlers as H   # noqa: E402  （必须先插 sys.path）


UID = sys.argv[1] if len(sys.argv) > 1 else (
    os.environ.get("GF_AUDIT_UID") or gfserver.account_uid())
FAILS = []
PASSES = []


def check(name, cond, detail=""):
    if cond:
        PASSES.append(name)
        print("  PASS  %-52s %s" % (name, detail))
    else:
        FAILS.append("%s %s" % (name, detail))
        print("  FAIL  %-52s %s" % (name, detail))


def numeric_csv(text):
    """逗号串是否全是十进制整数（空串不算）。"""
    parts = str(text or "").split(",")
    return bool(parts) and all(p.strip().isdigit() for p in parts)


def main():
    quests = H._career_quest_rows()
    grades = H._career_grade_rows()
    quest_ids = {H._career_int(r.get("id")) for r in quests}
    quest_ids.discard(0)
    quest_types = {str(r.get("type") or "") for r in quests} - {""}
    grade_group = {H._career_int(r.get("id")): H._career_int(r.get("group"))
                   for r in grades}
    all_groups = sorted({g for g in grade_group.values() if g > 0})
    print("static: 5167 rows=%d types=%d  5169 rows=%d  groups=%s"
          % (len(quests), len(quest_types), len(grades), all_groups))

    # ---------------------------------------------------------- Index/Quest
    print("\n[Index/Quest]")
    q = H.index_quest(UID, {})
    career = q.get("career")
    check("career is dict", isinstance(career, dict),
          type(career).__name__)
    check("career contains all 5167 ids", isinstance(career, dict)
          and quest_ids <= {int(k) for k in career if str(k).isdigit()},
          "ids=%d keys=%s" % (len(quest_ids),
                              len(career) if isinstance(career, dict) else "?"))
    check("career contains all 5167 types", isinstance(career, dict)
          and quest_types <= set(career), "types=%d" % len(quest_types))
    check("career values all str", isinstance(career, dict) and
          all(isinstance(v, str) for v in career.values()))
    check("career values all decimal", isinstance(career, dict) and
          all(str(v).isdigit() for v in career.values()))

    cg = q.get("career_quest_grade")
    check("Quest career_quest_grade is list", isinstance(cg, list),
          type(cg).__name__)
    cg = cg if isinstance(cg, list) else []
    check("Quest career_quest_grade non-empty", bool(cg), "n=%d" % len(cg))
    elem_ok = all(isinstance(e, dict)
                  and isinstance(e.get("grade_id"), int)
                  and isinstance(e.get("accomplish_quest_ids"), str)
                  and numeric_csv(e.get("accomplish_quest_ids"))
                  for e in cg)
    check("Quest grade elements {grade_id:int, accomplish_quest_ids:csv}",
          elem_ok)
    covered = sorted({grade_group.get(e.get("grade_id")) for e in cg}
                     - {None, 0})
    check("Quest grade covers all 5169 groups", covered == all_groups,
          "covered=%s missing=%s" % (covered,
                                     sorted(set(all_groups) - set(covered))))

    daily = q.get("daily") or {}
    check("daily block is dict", isinstance(daily, dict))
    check("daily daily_quest_list numeric csv",
          numeric_csv(daily.get("daily_quest_list")),
          repr(daily.get("daily_quest_list"))[:60])
    check("daily daily_quest_pool numeric csv",
          numeric_csv(daily.get("daily_quest_pool")))
    check("daily has end_time", isinstance(daily.get("end_time"), int))
    check("daily progress is dict", isinstance(daily.get("progress"), dict))

    # Index/Quest 的 weekly 是 WeeklyQuestOverallInfo 形状，不是 daily 形状：
    # DailyWeekQuestCtrl.InitData（0x2ec2c7c）读 weekly_quest_list /
    # weekly_quest_pool / locked_quest_list / weekly_accumulation。
    weekly = q.get("weekly") or {}
    check("weekly block is dict", isinstance(weekly, dict))
    for key in ("weekly_quest_list", "weekly_quest_pool", "locked_quest_list"):
        check("weekly %s numeric csv" % key, numeric_csv(weekly.get(key)),
              repr(weekly.get(key))[:60])
    check("weekly end_time is numeric str",
          isinstance(weekly.get("end_time"), str)
          and weekly.get("end_time").isdigit(),
          repr(weekly.get("end_time")))
    check("weekly has weekly_accumulation",
          "weekly_accumulation" in weekly,
          repr(weekly.get("weekly_accumulation"))[:60])
    check("weekly has no daily_quest_list",
          "daily_quest_list" not in weekly,
          repr(weekly.get("daily_quest_list"))[:60])

    weekly_ids = set(str(i) for i in H._quest_id_list(5189))
    daily_pool_ids = [p for p in str(daily.get("daily_quest_pool") or "").split(",")
                      if p.strip()]
    daily_list_ids = [p for p in str(daily.get("daily_quest_list") or "").split(",")
                      if p.strip()]
    daily_ids = set(str(i) for i in H._quest_id_list(5188))
    check("daily pool == 5188 full identity (21)",
          set(daily_pool_ids) == daily_ids and len(daily_pool_ids) == 21,
          "n=%d want=%d" % (len(daily_pool_ids), len(daily_ids)))
    check("daily list has exactly 8 ids", len(daily_list_ids) == 8,
          "n=%d list=%s" % (len(daily_list_ids),
                            daily.get("daily_quest_list")))
    check("daily list subset of pool",
          set(daily_list_ids) <= daily_ids,
          "extra=%s" % sorted(set(daily_list_ids) - daily_ids))
    check("daily list has no duplicates",
          len(set(daily_list_ids)) == len(daily_list_ids),
          "n=%d uniq=%d" % (len(daily_list_ids), len(set(daily_list_ids))))
    daily_rc = [p for p in str(daily.get("refresh_count") or "").split(",")
                if p.strip()]
    check("daily refresh_count length == list",
          len(daily_rc) == len(daily_list_ids),
          "rc=%d list=%d" % (len(daily_rc), len(daily_list_ids)))
    check("weekly ids == 5189 identity", set(
        str(weekly.get("weekly_quest_list") or "").split(","))
        == weekly_ids, "n=%d" % len(weekly_ids))
    check("weekly pool == 5189 identity",
          set(str(weekly.get("weekly_quest_pool") or "").split(","))
          == weekly_ids, "n=%d" % len(weekly_ids))

    # progress 的键必须是表里的 type（客户端 WeekQuestInfo 用 type 查），
    # 不是 identity；用 identity 会 KeyNotFoundException（r21 logcat:4475）。
    for key, block, tid in (("daily", daily, 5188), ("weekly", weekly, 5189)):
        keys = set(block.get("progress") or {})
        want = set(H._quest_type_keys(tid))
        check("%s progress keyed by %s.type" % (key, tid),
              want <= keys, "missing=%s" % sorted(want - keys))
        check("%s progress has no identity keys" % key,
              not (keys & set(str(i) for i in H._quest_id_list(tid))),
              "identity_keys=%s" % sorted(
                  keys & set(str(i) for i in H._quest_id_list(tid))))
    # weekly 的 progress 还必须含官方 41 键（WeekQuestInfo.get_IsAccomplished）。
    wk_keys = set(weekly.get("progress") or {})
    check("weekly progress has official 41 keys",
          set(H._WEEKLY_PROGRESS_KEYS) <= wk_keys, "n=%d" % len(wk_keys))
    check("weekly weekly_progress == progress",
          weekly.get("weekly_progress") == weekly.get("progress"))

    # ------------------------------------------ daily 抽签/刷新（纯函数）
    # 只调 _daily_roll / _daily_apply_refresh，不碰 data/daily_quest_state.json
    # （index_quest 为测试 UID 落的盘是允许的；这里额外断言 mtime 不变）。
    print("\n[daily roll/refresh]")
    daily_state_path = H.DAILY_QUEST_STATE_FILE
    state_mtime = (os.path.getmtime(daily_state_path)
                   if os.path.exists(daily_state_path) else None)

    day_start = H._bj_day_start(H.state.now())
    rec = H._daily_roll(UID, day_start)
    rows = H._daily_pool_rows()
    mtype = {r["id"]: r["mission_type"] for r in rows}
    quotas = H._daily_quotas()
    groups = {}
    for r in rows:
        groups.setdefault(r["mission_type"], set()).add(r["id"])
    rec_list = list(rec.get("list") or [])
    check("roll has exactly 8 ids", len(rec_list) == 8,
          "n=%d list=%s" % (len(rec_list), rec_list))
    check("roll list subset of 5188 pool", set(rec_list) <= set(mtype),
          "extra=%s" % sorted(set(rec_list) - set(mtype)))
    check("roll list has no duplicates",
          len(set(rec_list)) == len(rec_list),
          "n=%d uniq=%d" % (len(rec_list), len(set(rec_list))))
    got = {}
    for qid in rec_list:
        if qid in mtype:
            got[mtype[qid]] = got.get(mtype[qid], 0) + 1
    quota_ok = True
    quota_detail = []
    for group in sorted(set(got) | set(quotas)):
        want = min(int(quotas.get(group, 0)), len(groups.get(group, ())))
        quota_detail.append("%s:%d/%d" % (group, got.get(group, 0), want))
        if got.get(group, 0) != want:
            quota_ok = False
    check("roll per mission_type == clamped quota", quota_ok,
          " ".join(quota_detail))
    check("roll counts all zero", rec.get("counts") == [0] * len(rec_list),
          repr(rec.get("counts"))[:60])

    first = rec_list[0] if rec_list else 0
    cand = 0
    for r in rows:
        if r["mission_type"] == mtype.get(first) and r["id"] not in rec_list:
            cand = r["id"]
            break
    check("refresh candidate exists (same mission_type, unused)", cand > 0,
          "quest=%s cand=%s" % (first, cand))
    if cand:
        before = list(rec.get("counts") or [])
        rec2, changed = H._daily_apply_refresh(rec, first, cand)
        rec2_list = list(rec2.get("list") or [])
        check("apply_refresh changed", changed is True)
        check("apply_refresh len unchanged", len(rec2_list) == len(rec_list),
              "before=%d after=%d" % (len(rec_list), len(rec2_list)))
        idx = rec_list.index(first)
        after = list(rec2.get("counts") or [])
        # 协议语义 = used：被刷新位置 +1（新任务位置保持 0）。
        check("apply_refresh count is used semantics (+1)",
              idx < len(after) and idx < len(before)
              and after[idx] == before[idx] + 1,
              "idx=%d before=%s after=%s" % (idx, before, after))
        check("apply_refresh candidate in list", cand in rec2_list,
              repr(rec2_list))
        check("apply_refresh old id replaced", first not in rec2_list,
              repr(rec2_list))
        check("apply_refresh no duplicates",
              len(set(rec2_list)) == len(rec2_list),
              "n=%d uniq=%d" % (len(rec2_list), len(set(rec2_list))))
        check("apply_refresh does not mutate input",
              rec.get("list") == rec_list and rec.get("counts") == before)

    state_mtime_after = (os.path.getmtime(daily_state_path)
                         if os.path.exists(daily_state_path) else None)
    check("pure daily helpers do not write state file",
          state_mtime_after == state_mtime,
          "before=%s after=%s" % (state_mtime, state_mtime_after))

    # ------------------------------- daily 刷新（端到端：真入口 + 真落盘）
    # 上面的 check 只证明纯函数行为；这里走真实 handler
    # index_refresh_daily_quest，并把 DAILY_QUEST_STATE_FILE 指到临时目录，
    # 覆盖「刷新没反应」类回归：响应顶层 int 数组形状、替换结果、task_refresh
    # 上限和落盘。结束后恢复原状态文件路径。
    print("\n[daily refresh e2e]")
    e2e_dir = tempfile.mkdtemp(prefix="gf_daily_refresh_")
    try:
        H.DAILY_QUEST_STATE_FILE = os.path.join(
            e2e_dir, "daily_quest_state.json")
        q0 = H.index_quest(UID, {})
        raw0 = (q0.get("daily") or {}).get("daily_quest_list")
        ids = [int(x) for x in str(raw0 or "").split(",") if x.strip()]
        check("e2e index_quest daily list has 8 ids", len(ids) == 8,
              "n=%d list=%s" % (len(ids), raw0))
        if ids:
            first = ids[0]
            pos = ids.index(first)
            r = H.index_refresh_daily_quest(UID, {"daily_quest_id": first})
            rc = r.get("refresh_count")
            new_list = r.get("daily_quest_list")
            check("e2e refresh_count is list[int]",
                  isinstance(rc, list)
                  and all(isinstance(x, int) for x in rc),
                  type(rc).__name__)
            check("e2e daily_quest_list is list[int]",
                  isinstance(new_list, list)
                  and all(isinstance(x, int) for x in new_list),
                  type(new_list).__name__)
            rc = rc if isinstance(rc, list) else []
            new_list = new_list if isinstance(new_list, list) else []
            check("e2e refresh arrays both length 8",
                  len(rc) == 8 and len(new_list) == 8,
                  "rc=%d list=%d" % (len(rc), len(new_list)))
            check("e2e refreshed id replaced",
                  len(new_list) == len(ids) and first not in new_list,
                  "first=%s list=%s" % (first, new_list))
            check("e2e new ids subset of 5188 pool",
                  set(new_list) <= set(mtype),
                  "extra=%s" % sorted(set(new_list) - set(mtype)))
            # 协议语义：刷新计数按「位置」索引，只有被刷位置 +1。
            check("e2e refresh_count marks only refreshed slot",
                  len(rc) == len(ids) and pos < len(rc) and rc[pos] == 1
                  and rc.count(1) == 1,
                  "pos=%d rc=%s" % (pos, rc))
            daily_resp = r.get("daily") or {}
            resp_ids = [p for p in str(
                daily_resp.get("daily_quest_list") or "").split(",")
                if p.strip()]
            resp_rc = [p for p in str(
                daily_resp.get("refresh_count") or "").split(",")
                if p.strip()]
            check("e2e response daily CSV list/count both 8",
                  len(resp_ids) == 8 and len(resp_rc) == 8,
                  "list=%d rc=%d" % (len(resp_ids), len(resp_rc)))
            q1 = H.index_quest(UID, {})
            d1 = q1.get("daily") or {}
            disk_ids = [int(x) for x in
                        str(d1.get("daily_quest_list") or "").split(",")
                        if x.strip()]
            disk_rc = [int(x) for x in
                       str(d1.get("refresh_count") or "").split(",")
                       if x.strip()]
            check("e2e refreshed list persisted",
                  disk_ids == new_list,
                  "resp=%s disk=%s" % (new_list, disk_ids))
            check("e2e refresh counts persisted",
                  disk_rc == rc, "resp=%s disk=%s" % (rc, disk_rc))
            # 同一位置再刷一次：task_refresh 必须拦住，返回 refresh_error
            # 且列表/计数保持原样（双击/重放幂等）。
            again_id = new_list[pos] if pos < len(new_list) else first
            r2 = H.index_refresh_daily_quest(
                UID, {"daily_quest_id": again_id})
            check("e2e second refresh blocked by task_refresh",
                  r2.get("refresh_error") == 1,
                  repr(r2.get("refresh_error")))
            check("e2e blocked refresh keeps list/counts",
                  r2.get("daily_quest_list") == new_list
                  and r2.get("refresh_count") == rc,
                  "list=%s rc=%s" % (r2.get("daily_quest_list"),
                                     r2.get("refresh_count")))
    finally:
        H.DAILY_QUEST_STATE_FILE = daily_state_path
        shutil.rmtree(e2e_dir, ignore_errors=True)


    # --------------------------------------------------------------- home
    print("\n[Index/home]")
    h = H.home(UID, {})
    weekly = h.get("weekly")
    check("home weekly is not {}", isinstance(weekly, dict) and bool(weekly),
          type(weekly).__name__)
    weekly = weekly if isinstance(weekly, dict) else {}
    for key in ("id", "user_id", "refresh_count", "weekly_quest_list",
                "accomplish_quest_list", "locked_quest_list", "end_time",
                "weekly_accumulation", "progress"):
        check("home weekly has %s" % key, key in weekly)
    check("home weekly weekly_quest_list numeric csv",
          numeric_csv(weekly.get("weekly_quest_list")))
    check("home weekly end_time is int/str",
          isinstance(weekly.get("end_time"), (int, str))
          and str(weekly.get("end_time")).isdigit())
    check("home weekly progress is dict",
          isinstance(weekly.get("progress"), dict))
    wp = weekly.get("progress") if isinstance(weekly.get("progress"), dict) else {}
    want_wk = set(H._quest_type_keys(5189))
    check("home weekly progress keyed by 5189.type", want_wk <= set(wp),
          "missing=%s" % sorted(want_wk - set(wp)))
    check("home weekly progress has official 41 keys",
          set(H._WEEKLY_PROGRESS_KEYS) <= set(wp),
          "n=%d" % len(wp))
    check("home weekly progress has no identity keys",
          not (set(wp) & set(str(i) for i in H._quest_id_list(5189))),
          "identity_keys=%s" % sorted(
              set(wp) & set(str(i) for i in H._quest_id_list(5189))))

    hg = h.get("career_quest_grade")
    check("home career_quest_grade is dict", isinstance(hg, dict),
          type(hg).__name__)
    hg = hg if isinstance(hg, dict) else {}
    check("home career_quest_grade covers all groups",
          {int(k) for k in hg if str(k).isdigit()} == set(all_groups),
          "keys=%s groups=%s" % (sorted(hg), all_groups))
    check("home career_quest_grade values are 5169 grade ids",
          all(str(v).isdigit() and int(v) in grade_group
              for v in hg.values()))

    # ------------------------------------------------------------ listTodo
    print("\n[Index/listTodo]")
    t = H.index_list_todo(UID, {})
    check("listTodo is dict", isinstance(t, dict))
    check("listTodo not unhandled",
          "gfserver_unhandled" not in json.dumps(t)[:2000])
    for key in ("career_quest_grade", "event_prize_level", "theater",
                "bingo", "carnival", "chess", "gasha", "sangvis_gasha"):
        check("listTodo has %s" % key, key in t)
    lt = t.get("career_quest_grade")
    check("listTodo career_quest_grade is list", isinstance(lt, list),
          type(lt).__name__)
    lt = lt if isinstance(lt, list) else []
    check("listTodo career_quest_grade non-empty", bool(lt), "n=%d" % len(lt))
    check("listTodo grade elements have required keys",
          all(isinstance(e, dict) and isinstance(e.get("grade_id"), int)
              and isinstance(e.get("accomplish_quest_ids"), str)
              for e in lt))

    # --------------------------------------------------------- 领奖端点
    print("\n[Index/QuickGetQuestsResourceInMails]")
    if os.environ.get("GF_AUDIT_SKIP_CLAIM") == "1":
        print("  SKIP  按 GF_AUDIT_SKIP_CLAIM=1 跳过领奖（会写邮件/账本）")
    else:
        done = H._career_done_ids(H.state.load())
        claimed = H._career_claimed_ids()
        todo = sorted(done - claimed)
        qid = todo[0] if todo else 0
        req = {"type": 21}
        if qid:
            req["career_ids"] = [qid]
        resp = H.quick_get_quests_resource_in_mails(UID, req)
        check("claim response is dict", isinstance(resp, dict))
        check("claim has Quest package", isinstance(resp.get("Quest"), dict))
        ids = resp.get("career_mail_ids")
        check("claim career_mail_ids is list", isinstance(ids, list),
              type(ids).__name__)
        if qid:
            check("claim created exactly one mail", len(ids) == 1,
                  "quest=%s mails=%s" % (qid, ids))
            check("claim mail id is int", all(isinstance(i, int) for i in ids))
            ledger = H._career_ledger_load()["claimed"]
            check("claim ledger records quest", str(qid) in ledger,
                  "quest=%s" % qid)
            again = H.quick_get_quests_resource_in_mails(
                UID, {"type": 21, "career_ids": [qid]})
            check("claim is idempotent", again.get("career_mail_ids") == [],
                  repr(again.get("career_mail_ids")))
        else:
            print("  INFO  没有“已达标未领”的生涯任务，只校验空响应形状")

    print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
    if FAILS:
        for item in FAILS:
            print("  - " + item)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
