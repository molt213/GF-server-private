"""定向 BL 扫描：SavePerformance / HavePerformance / ClearMissionPlayerPerfab 等
（DeploymentPerform 键的读写方）以及续战回放链上的 LoadAllAction/PlayMoveRecord/CreateTeam。
复用 find_save_callers 的扫描与归属函数。
"""
import sys

sys.path.insert(0, r"D:\claude\gf\gfserver\tools")
import find_save_callers as fsc  # noqa: E402

extra = {
    "MissionAction::SavePerformance": 0x295A820,
    "MissionAction::HavePerformance": 0x295A930,
    "MissionAction::ClearMissionPlayerPerfab": 0x295A9C4,
    "LoadAllAction(0x20dac54)": 0x20DAC54,
    "PlayMoveRecord(0x208719c)": 0x208719C,
    "CreateTeam(0x2089d14)": 0x2089D14,
}
callers = fsc.scan_bl(set(extra.values()))
for name, va in extra.items():
    print("\n%s @%#x:" % (name, va))
    for s in sorted(callers.get(va, [])):
        on, delta = fsc.owner(s)
        print("   site %#x -> %s (+%#x)" % (s, on, delta))
    if not callers.get(va):
        print("   (no direct call site found)")
