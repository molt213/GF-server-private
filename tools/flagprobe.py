"""方法执行指纹：IL2CPP 方法体开头的懒初始化字节（`ldrb w8,[x,#imm] ; tbnz ... ;
... ; strb #1,[x,#imm]`，x 指向 0x7f4-/0x7f5- 页的全局 flag 区）。

- 静态：反汇编方法体，抽出它的 flag 页:偏移。
- 运行时：读该字节（在 BASE+off 处）。非 0 = 该方法体在本进程执行过至少一次。

用法: python flagprobe.py <pid> [va ...]
不给 va 时用内置清单（MissionAction/Deployment 关键方法）。
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool as dt  # noqa: E402
from capstone.arm64 import ARM64_OP_MEM  # noqa: E402

BASE = 0x400023A00000

DEFAULT = {
    "MissionAction::LoadSpotaction": 0x296111C,
    "MissionAction::LoadAllyDeployData": 0x2960508,
    "MissionAction::SavePerformEffect": 0x2959118,
    "MissionAction::SavePerformEffectConfig": 0x29596CC,
    "MissionAction::LoadPerformEffectConfig": 0x2959F90,
    "MissionAction::ClearPerformEffectConfig": 0x2959F80 - 0x18,
    "MissionAction::SavePlayingMoudleConfig": 0x295A438,
    "MissionAction::GetSaveMoudleConfig": 0x295A540,
    "MissionAction::SavePerformance": 0x295A820,
    "MissionAction::HavePerformance": 0x295A930,
    "MissionAction::ClearMissionPlayerPerfab": 0x295A9C4,
    "MissionAction::.ctor": 0x295C1C4,
    "MissionAction::LoadMoveStepData": 0x295EE70,
    "MissionAction::ReadTeamGunHp": 0x295F8D0,
    "DeploymentController::LoadAllAction": 0x20DAC54,
    "DeploymentController::PlayMoveRecord": 0x208719C,
    "DeploymentController::CreateTeam": 0x2089D14,
    "DeploymentController::InitTeamSpots": 0x20A00E8,
    "DeploymentController::InitCheckPlayperfomance": 0x20A3A6C,
    "DeploymentBackgroundController::RequestMissionCombinationHandle": 0x2F8C440,
    "DeploymentBackgroundController::OnApplicationQuit": 0x2F9522C,
    "Map::CreateMap?": 0x2F800A4,
}


def flag_of_method(va):
    """从方法体静态抽 (page_elf_va, imm) flag；失败返回 None。"""
    lines = []
    try:
        insns = list(dt.md.disasm(
            dt.raw[dt.v2o(va):dt.v2o(va) + 40 * 4], va))
    except Exception:  # noqa: BLE001
        return None
    page = None
    for ins in insns:
        if ins.mnemonic == "adrp" and len(ins.operands) == 2:
            p = ins.operands[1].imm
            page = p if 0x7F40000 <= p <= 0x7F60000 else None
            continue
        if ins.mnemonic == "ldrb" and page is not None and len(ins.operands) == 2:
            op1 = ins.operands[1]
            if op1.type == ARM64_OP_MEM and op1.mem.disp >= 0:
                return page + op1.mem.disp
    return None


def main():
    pid = int(sys.argv[1])
    targets = DEFAULT
    if len(sys.argv) > 2:
        targets = {("va_%s" % a): int(a, 16) for a in sys.argv[2:]}
    # 静态抽取
    table = {}
    for name, va in targets.items():
        f = flag_of_method(va)
        table[name] = f
    # 运行时读取
    import rtlit  # noqa: E402
    rtlit.PID = pid
    for name, f in table.items():
        if f is None:
            print("%-52s flag=<extract-failed>" % name)
            continue
        try:
            b = rtlit.read(BASE + f, 1)[0]
            print("%-52s flag[%#x]=%d %s" % (name, f, b, "RAN" if b else "-"))
        except ValueError:
            print("%-52s flag[%#x]=<unmapped>" % (name, f))


if __name__ == "__main__":
    main()
