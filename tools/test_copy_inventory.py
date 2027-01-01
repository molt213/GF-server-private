"""Select executable sources for the disposable copy, not production tools."""
# All Python in the tools tree is denied by default. Only these reviewed entry
# points / local dependencies are executable in a fresh copy. Keep this separate
# from the verifier's AST table so omission/mismatch cannot silently pass.
TOOLS_PY = frozenset('''
_m33verify/gs1_check.py _m33verify/gs2_check.py _m33verify/gs3_check.py _m33verify/gs4_check.py
_m33verify/gs5_check.py _m33verify/gs6_check.py _m33verify/gs7_check.py _m33verify/s4_combine_dryrun.py
_m33verify/s1_squad_skill.py _m33verify/s2_equip_dryrun.py _m33verify/s3_contract_dryrun.py
_m33verify/s5_gift_verify.py _m33verify/s6_datacell_dryrun.py
_m33verify/s6_envelope.py _m33verify/s7_impulse_dryrun.py
_m33verify/s13_defer_survey.py _m33verify/s13_l1_squad_view.py _round3/verify_17204.py
_verify_borrow_counter.py _verify_factory_fix.py _verify_gasha.py _verify_rescue.py _verify_sixfix.py
_g6b_probe.py _probe_daily_r14.py _hit_gemtoitem.py test_live_probe.py
career_audit.py check_uid_follows_save.py friend_audit.py friend_teamguns_check.py
make_test_isolation.py mall_admin/expand.py regression_check.py repo_test_temp.py simulate_pools.py
split_check.py test_battle_ledger.py test_copy_fs.py test_copy_inputs.py test_copy_inventory.py
 test_copy_runtime.py test_fixwiring.py test_isolation.py test_isolation_lua.py test_isolation_probes.py
 test_passbuy_response.py test_peer_lua.py test_v022_seed_mail_business.py test_v022_switch_business.py
 trim_manifest.py verify_battle_fixes.py verify_daily.py
 verify_factory.py verify_gasha_draw.py verify_historical_contracts.py verify_plan2.py
 verify_resource_manifest.py verify_test_isolation.py
'''.split())


ROOT_EXECUTABLE_SUFFIXES = frozenset({'.bat', '.cmd', '.ps1', '.psm1', '.sh', '.exe', '.com',
                                       '.dll', '.msi', '.jar', '.py', '.pyw', '.vbs', '.js', '.wsf', '.lnk'})


def tool_exclusion(rel):
    if len(rel.parts) == 1 and rel.suffix.casefold() in ROOT_EXECUTABLE_SUFFIXES:
        return 'host launcher is not part of the offline copy'
    if rel.parts[0].casefold() != 'tools':
        return None
    ext = rel.suffix.casefold()
    if ext in {'.py', '.pyw'} and rel.as_posix()[6:] not in TOOLS_PY:
        return 'outside reviewed offline tool inventory'
    if ext in {'.ps1', '.cmd', '.bat', '.sh', '.exe', '.dll', '.jar', '.class', '.com'}:
        return 'outside reviewed offline tool inventory'
    return None
