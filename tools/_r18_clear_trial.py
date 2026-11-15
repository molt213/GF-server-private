#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R18：清掉 l1.json 里残留的防御演习占位（trial_id / battle_team）。

背景（2026-11-02 实机定位）：
  server/content/player/l1.json 的 trial_exercise_info 残留
  trial_id="131" / battle_team="6"，且 user_record 里没有任何付费会话键。
  客户端 Index/index 响应处理协程凭 trial_exercise_info 恢复那场演习：
  用户数据解析成功 → LoginController:EnterGame → 紧接着
  BattleUIDefenseTrialLoadingController:Open，约 16 秒后判负并发
  Mission/endTrialExercise{if_win:0}；旧 handlers.mission_end_trial_exercise
  的败局分支不清 trial_id，于是无限重放（历史 114 次，全 win=0）。
  handlers 侧已补「无会话且未推进游标 → 清 trial_id/battle_team」的修复
  （见 server/handlers.py mission_end_trial_exercise），本工具负责把**已经在
  档里的残留**一次性清掉。

口径：
  * 写档一律走 server/state.py 的 state.mutate（原子替换 + l1.changes.log）。
  * 只动 trial_exercise_info.trial_id / battle_team 两个键，置 "0"；
    start_trial_id / team_ids / guns_info / guns_dps / cheat /
    trial_with_user_info 全部原样保留。
  * 真执行前把 l1.json 备份到 server/content/player/l1.json.bak_r18
    （已存在则保留最早那份，不覆盖），并打印两边的 sha256 供复核。
  * --restore 只把这两个字段还原成备份里的值（不整档覆盖，避免把这之后
    的其它玩家进度一起回滚）；备份整档仍在 .bak_r18 里。

用法：
    python tools/_r18_clear_trial.py --dry      # 只打印，不写盘
    python tools/_r18_clear_trial.py            # 真执行（自动备份）
    python tools/_r18_clear_trial.py --restore  # 还原两个字段（走 mutate）
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent / "server"
L1 = SERVER / "content" / "player" / "l1.json"
BAK = SERVER / "content" / "player" / "l1.json.bak_r18"

sys.path.insert(0, str(SERVER))
import state  # noqa: E402  （导入即用 state 里写死的绝对 L1 路径）

KEYS = ("trial_id", "battle_team")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def trial_view(d):
    te = d.get("trial_exercise_info")
    if not isinstance(te, dict):
        return {}
    return {k: te.get(k) for k in KEYS}


def show(label, d):
    te = d.get("trial_exercise_info")
    print("%s trial_exercise_info=%s" % (label, json.dumps(
        trial_view(d), ensure_ascii=False)))
    if isinstance(te, dict):
        print("   保留键: start_trial_id=%r team_ids=%r guns_info=%s "
              "guns_dps=%s cheat=%r"
              % (te.get("start_trial_id"), te.get("team_ids"),
                 "有" if te.get("guns_info") else "空",
                 "有" if te.get("guns_dps") else "空", te.get("cheat")))
    rec = d.get("user_record") or {}
    sess = {k: v for k, v in rec.items() if "trial_exercise_paid" in k}
    print("   付费会话键=%r" % (sess,))


def _mutate_fields(values, note):
    """把 trial_exercise_info 的 KEYS 写成 values；返回 (旧值, 新值)。"""

    def apply(d):
        te = d.setdefault("trial_exercise_info", {})
        old = {k: te.get(k) for k in KEYS}
        for k in KEYS:
            te[k] = str(values[k])
        return old

    old = state.mutate(apply, note)
    d = state.load()
    return old, trial_view(d)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    dry = "--dry" in argv
    restore = "--restore" in argv
    if dry and restore:
        raise SystemExit("--dry 与 --restore 不能同时用")

    d = state.load()
    print("L1=%s" % L1)
    print("sha256(before)=%s" % sha256(L1))
    show("当前", d)

    if restore:
        if not BAK.is_file():
            raise SystemExit("备份不存在，无法还原: %s" % BAK)
        bd = json.loads(BAK.read_text(encoding="utf-8"))
        bte = bd.get("trial_exercise_info") or {}
        vals = {k: str(bte.get(k) if bte.get(k) is not None else "0")
                for k in KEYS}
        print("备份 %s（sha256=%s）里的值=%s"
              % (BAK, sha256(BAK), json.dumps(vals, ensure_ascii=False)))
        if dry:
            print("dry run：不写盘")
            return 0
        old, new = _mutate_fields(
            vals, "R18 clear_trial --restore trial_id/battle_team=%s/%s"
            % (vals["trial_id"], vals["battle_team"]))
        print("旧值=%s 新值=%s"
              % (json.dumps(old, ensure_ascii=False),
                 json.dumps(new, ensure_ascii=False)))
        print("sha256(after)=%s" % sha256(L1))
        return 0

    if BAK.is_file():
        print("备份已存在（保留最早那份，不覆盖）: %s sha256=%s"
              % (BAK, sha256(BAK)))
    if dry:
        print("  真执行将先备份到: %s" % BAK)
        print("  计划: trial_id %r -> '0', battle_team %r -> '0'"
              % (trial_view(d).get("trial_id"),
                 trial_view(d).get("battle_team")))
        print("dry run：不写盘")
        return 0

    if not BAK.is_file():
        shutil.copy2(L1, BAK)
        print("已备份 -> %s sha256=%s" % (BAK, sha256(BAK)))
    old, new = _mutate_fields(
        {"trial_id": "0", "battle_team": "0"},
        "R18 clear_trial 清残留演习占位 trial_id/battle_team=%r->0/%r->0"
        % (trial_view(d).get("trial_id"), trial_view(d).get("battle_team")))
    print("旧值=%s 新值=%s"
          % (json.dumps(old, ensure_ascii=False),
             json.dumps(new, ensure_ascii=False)))
    print("sha256(after)=%s" % sha256(L1))
    if new.get("trial_id") != "0" or new.get("battle_team") != "0":
        raise SystemExit("!! 写后校验失败: %r" % (new,))
    print("OK：trial_id/battle_team 已清零（其余键保留）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
