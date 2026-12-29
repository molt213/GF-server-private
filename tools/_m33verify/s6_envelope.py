"""S6 复核：Dorm/get_data_cell 是否走标准 '#'+gzip 信封（不落盘、不发请求）。

做法：import gfserver 模块（其 main() 在 __main__ 守卫内，import 无副作用），
程序化断言 'Dorm/get_data_cell' 不在 PLAIN_ACK_ROUTES；再用 gfcrypto 复刻
gfserver.serve_gateway 的两条响应分支，验证客户端解出来的载荷类型。
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import local_regular, require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root(Path(__file__).absolute().parents[2])
# Supply only an authorized, sanitized evidence fixture in the copy.
CRASHLOG = ROOT / '.tmp/s6_crashlog.txt'
if local_regular(ROOT, CRASHLOG, missing=True) is None:
    print('输入缺失，未运行：.tmp/s6_crashlog.txt（须提供获授权的脱敏日志证据）')
    raise SystemExit(1)
enter_copy(ROOT)

import gfcrypto  # noqa: E402
import gfserver  # noqa: E402

SRC = ROOT / 'server/gfserver.py'
text = SRC.read_text(encoding="utf-8")

KEY = "Dorm/get_data_cell"
print("PLAIN_ACK_ROUTES =", sorted(gfserver.PLAIN_ACK_ROUTES))
print("%s in PLAIN_ACK_ROUTES -> %s" % (KEY, KEY in gfserver.PLAIN_ACK_ROUTES))
assert KEY not in gfserver.PLAIN_ACK_ROUTES

# 注释块确实存在（file:line）
lines = text.splitlines()
for i, ln in enumerate(lines, 1):
    if "get_data_cell" in ln and ln.lstrip().startswith("#"):
        print("gfserver.py:%d %s" % (i, ln))

# 响应分支复刻（gfserver.py:672-699）
sign = "0" * 32
resp = {"base_cell": 450, "senior_cell": 180,
        "surplus_datacell": {"base": 0, "senior": 0}}
payload = json.dumps(resp, ensure_ascii=False)

# 1) 非 PLAIN_ACK 分支：'#' + gzip 信封（客户端 DecodeWithGzip → JSON dict）
body_std = "#" + gfcrypto.encode_json_text(payload, sign)
plain = gfcrypto.decode(body_std[1:], sign)
obj = json.loads(plain.decode("utf-8"))
print("\n[标准信封] 前缀=%r 解出=%s -> %s" % (body_std[0], plain[:80], type(obj).__name__))
assert isinstance(obj, dict) and set(obj) == {"base_cell", "senior_cell", "surplus_datacell"}

# 2) PLAIN_ACK 分支（已废弃的误挂）：不 gzip、不带 '#'，客户端按 "[]" 校验
body_plain = gfcrypto.encode_bytes(payload, sign)
dec_plain = gfcrypto.decode(body_plain, sign)
print("[明文 ack]  无 '#'，解出=%r（客户端 CheckONE 要求 == b'[]'）" % dec_plain[:60])
assert dec_plain != b"[]", "若相等则该端点可安全走明文 ack"

# 3) 复现 2026-10-11 17:31 crashlog 的失败样本：明文 ack 回 []
empty_plain = gfcrypto.encode_bytes(json.dumps([]), sign)
dec_empty = gfcrypto.decode(empty_plain, sign)
print("[复现] 明文 ack 回 [] -> 客户端拿到 %r -> LitJson 解析成数组 -> "
      "EnsureDictionary 抛 'Instance of JsonData is not a dictionary'" % dec_empty)
assert dec_empty == b"[]"

# 4) 该 crashlog 行确实存在（证据）
crash = CRASHLOG.read_text(
    encoding="utf-8", errors="replace")
hits = [m.start() for m in re.finditer("RequestDormGetDataCell.SuccessJsonHandleData", crash)]
print("\ncrashlog 中 RequestDormGetDataCell.SuccessJsonHandleData 出现 %d 次" % len(hits))
assert hits
print("OK 信封与 PLAIN_ACK 结论成立")
