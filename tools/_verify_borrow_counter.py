"""验证 Mission/reinforceFriendTeam 的「本日已使用支援次数」记账与去重。

跑完自动把 l1.json 还原成跑之前的样子，不留副作用。
用法: python tools/_verify_borrow_counter.py
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root()
enter_copy(ROOT)
L1 = ROOT / "server" / "content" / "player" / "l1.json"
BAK = ROOT / ".tmp" / "_l1_before_borrow_test.json"

shutil.copyfile(L1, BAK)


def val():
    d = json.loads(L1.read_text(encoding="utf-8"))
    return (d.get("user_friend_info") or {}).get("borrow_team_today")


try:
    import handlers  # noqa: E402

    print("before:", val())
    req = {"spot_id": 260, "friend_team_id": -3329382, "group_id": 1}
    r1 = handlers.mission_reinforce_friend_team("9900001", dict(req))
    print("call1 guns=%d ->" % len(r1.get("guns") or []), val())
    r2 = handlers.mission_reinforce_friend_team("9900001", dict(req))
    print("call2(dup) guns=%d ->" % len(r2.get("guns") or []), val())
    tg = handlers.friend_team_guns("9900001", {"mission_id": 156})
    print("teamGuns.borrow_team_today:", tg.get("borrow_team_today"))
finally:
    shutil.copyfile(BAK, L1)
    BAK.unlink()
    print("restored:", val())
