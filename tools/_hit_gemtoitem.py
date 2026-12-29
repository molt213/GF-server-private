"""Mall/gemToItem 直连验收的**离线**信封工具（不含任何出站 HTTP 代码）。

网络那一发用 curl（ask 指定的手法），本文件只做三件事：
  enc  <json>    → 按会话 sign 封 outdatacode（server/gfcrypto.py:107 encode_bytes）
  dec  <b64>     → 解响应 payload（响应是 "#" + encode_json_text，见 gfserver.py:712）
  snap           → 打印 L1 里 gem / 道具 10606 / battlepass_pt_item["10606"]

会话 sign 派生见 server/gfserver.py:93 sign_for(openid)。
"""
import json
import os
import sys

from pathlib import Path

ENTRY_ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ENTRY_ROOT / 'tools'))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root(ENTRY_ROOT)
enter_copy(ROOT)
SERVER = ROOT / 'server'

import gfserver  # noqa: E402  （uid/openid/sign 的唯一事实源）
import gfcrypto  # noqa: E402

UID = gfserver.account_uid()          # 跟随当前存档 uid
OPENID = gfserver._openid_for(UID)
L1 = os.path.join(SERVER, "content", "player", "l1.json")
SIGN = gfserver.sign_for(OPENID)


def snap():
    """探针关心的三处 L1 状态（值多为字符串，原样打印便于比对）。"""
    with open(L1, encoding="utf-8") as f:
        d = json.load(f)
    items = d.get("item_with_user_info") or []
    it = [r.get("number") for r in items if str(r.get("item_id")) == "10606"]
    return {
        "gem": (d.get("user_info") or {}).get("gem"),
        "item_10606": it[0] if it else None,
        "bp_pt_10606": (d.get("battlepass_pt_item") or {}).get("10606"),
    }


cmd = sys.argv[1] if len(sys.argv) > 1 else "snap"
if cmd == "enc":
    print("uid=%s&outdatacode=%s&req_id=9003"
          % (UID, gfcrypto.encode_bytes(sys.argv[2], SIGN)))
elif cmd == "sig":
    # 客户端 Event/letterIndex 走 signcode：密文解出来就是会话 sign 本身。
    print("uid=%s&signcode=%s&req_id=9201"
          % (UID, gfcrypto.encode_bytes(SIGN, SIGN)))
elif cmd == "sign":
    print(SIGN)
elif cmd == "dec":
    raw = sys.argv[2]
    print(gfcrypto.decode(raw[1:] if raw.startswith("#") else raw, SIGN)
          .decode("utf-8", "replace"))
elif cmd == "snap":
    print(json.dumps(snap(), ensure_ascii=False))
else:
    sys.exit("unknown cmd: %r" % cmd)
