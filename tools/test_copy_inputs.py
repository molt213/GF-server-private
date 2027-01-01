"""Exact exceptions to the test-copy directory exclusions."""
# Main session rulings, 2026-12-27: four exact CDN files and two gate inputs.
# 2026-01-01: 首充两张官方 CDN 顶层原图加入必需输入（regression_check.t_recharge_art）。
# Never enumerate the source android3060 directory.
CDN_DIR = 'server/data/cdn'
ANDROID_CDN_DIR = f'{CDN_DIR}/android3060'
CDN_INPUTS = {
    f'{ANDROID_CDN_DIR}/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab': 'regression_check.py:12539-12565',
    f'{ANDROID_CDN_DIR}/00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab': 'verify_plan2.py:3511-3521',
    f'{ANDROID_CDN_DIR}/00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab.pre_opspv.bak': 'verify_plan2.py:3511-3521',
    f'{ANDROID_CDN_DIR}/eEDfVllLejFKXxMxbrOjP4JZWzbEUxn5aBmtTI2u21OhRMTAKbuHdW7DvVzl3Y4Ricoacb3060':
        'verify_resource_manifest.py:954-956,987,1045; least sizeOriginal in audio_seed_rows.json',
    f'{CDN_DIR}/recharge_20180330.png':
        'regression_check.py:t_recharge_art (PR5 ensure_recharge_art)',
    f'{CDN_DIR}/934d99ca5ea269c0_draw_210630001.png':
        'regression_check.py:t_recharge_art (PR5 ensure_recharge_art)',
}
GATE_INPUTS = {
    '.tmp/dev_l1_20261215.json': 'regression_check.py:4036-4049 and 41085da7 regression_check.py:1968',
    '.tmp/dev_l1_now.json': 'regression_check.py:4333 and main session fixed gate input',
}
PEER_LUA_SOURCE = 'tools/tests/lua_callbacks.py'
# Preserve the original bytes, but never install this CLI at the depth where
# its workspace parent would be the source checkout.
PEER_LUA_COPY = 'tools/tests/lua_callbacks.py.source'
FETCH_SOURCE = 'tools/fetch_resources.py'  # regression_check.t_resource_manual_marker uses this exact implementation
FETCH_COPY = FETCH_SOURCE + '.source'
PATCH_ACTIVE_LUA_SOURCE = 'tools/patch_active_lua.py'  # d verifies this publisher by AST only
PATCH_ACTIVE_LUA_COPY = PATCH_ACTIVE_LUA_SOURCE + '.source'

# Optional handoffs, never copied: absent data must produce a nonzero "not run".
# Unlike these, the eight CDN_INPUTS/GATE_INPUTS above are required and exact.
HANDOFF = {
    'tools/friend_teamguns_check.py': ('.tmp/teamguns_raw.json', '既有脱敏好友测试夹具；不自动复制官方原始抓包'),
    'tools/split_check.py': ('.tmp/before_names.json', '固定的拆分前指纹；不使用现行源码生成期望'),
}
EVIDENCE_HANDOFF = {
    'tools/_m33verify/s6_envelope.py': ('.tmp/s6_crashlog.txt', '获授权的脱敏日志证据'),
    'tools/_m33verify/s7_impulse_dryrun.py': ('.tmp/s7_l1.json.pre4507grant.bak', '获授权的历史存档夹具'),
}
