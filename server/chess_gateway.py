"""兵棋（FlightChess）socket 网关 —— 对局协议实现。

线格式（`SocketHelper::Send` / `SocketRequest::Serialize` / `DataHolder::IsFinished`）：
  [uint32 小端 payloadLen][int16 小端 protocolId][protobuf 字节]
  payloadLen = 2 + protobuf 长度（长度本身不含头 4 字节）。全程小端。

入口链（2026-10-13 侦察，见会话记录）：
  客户端点兵棋 → POST Index/guildGetGameSign（body `{}`）拿 `{gateway_url,
  sessionKey, guid}`；`gateway_url` 是**纯文本 "ip:port"（无 scheme）** →
  客户端 Split(':') → SocketHelper.Connect → 连到本文件启动的 TCP 监听。

已实证的协议号（证据逐条见下方常量注释）：
  6001  C_VerifySession  → 16001 S_VerifySession（客户端不读内容 → 空体）
  5999  C_HeartBeat      → 15999 S_HeartBeat
  8150  C_ChessLobbyConnect → 18150 S_ChessLobbyConnect（不读字段 → 空体）
  8010  C_ChessLobbyCreateRoom → 18010 S_ChessLobbyCreateRoom{1: roomId}
  8090  C_ChessLobbyStartGame  → 18090 S_ChessLobbyStartGame{1: missionId}
  8200  C_ChessLobbyStartTutorial → 也回 18090（S_ChessLobbyStartTutorial 无 C# 监听）
  7230  C_ChessCheckRoomIsReady → **17224 S_GameStage（体可空）**
  7213  C_ChessInit（空体）      → 17208 S_ChessInitInfo

运行：nohup python chess_gateway.py >> logs/chess_gateway.log 2>&1 &
自测：python chess_gateway.py --selftest              # 离线：帧编解码 + 1 真人 + 3 AI 模拟局
      python chess_gateway.py --live 127.0.0.1:19711       # 连指定网关走握手

------------------------------------------------------------------------------
【2026-10-14 修「兵棋人机局棋子不可见」】（根因=17204 的 GunImage 恒 0）

  客户端链路（运行进程反汇编，VA 见下）：OnGetResponseChessInfo(0x34f28ac)
  逐 slot 读 GunId/GunImage/GunType/uid/Skin → PlayerChessData..ctor(0x37903b4)
  → FlightChessData.chessDatas.Add(chessData, -1)（GetID=GunId，**全批去重键**）
  → HandleChessTeam → GenerateAllChesses(0x25970c0) → 虚表槽 [klass+0x1d8] =
  PlayerChessData.get_code(0x378e9f8)。

  get_code 先调 PlayerChessData.get_gunInfo(0x378e93c)：用 [this+0x14]=GunImage
  当键查 GameData.statics+0x1a0 的 tBaseDatas<GunInfo>——就是 STC 5005 枪表
  （运行内存实测 675 条，键 = 5005 第 1 列，**没有 0**）。GunImage=0 → 查表
  未命中返回 null → get_code / InitAsPlayerChess(0x339f844) 的内联判空抛
  NullReferenceException → 一个棋子都建不出来（crashlog.txt:10617-10619），
  后续走子/战斗动画再取不到棋子继续 NRE。

  修法：GunImage = 枪 id（必落在 5005 内，见 guninfo_ids()/gun_type_of_id()），
  且 GunId/GunImage 必须在 4 个玩家的 8×4 个成员里**全局唯一**（客户端
  tBaseDatas 去重；历史事故「数据中存在重复id！1」）。真人编队优先用玩家实际
  持有的枪（content/player/l1.json → gun_with_user_info[*].gun_id），机器人仍用
  5146 default_gun 的 6 组。selftest 覆盖：S_ChessGunInfo.gunImage(5005) /
  selftest_team（唯一性+持枪）。

------------------------------------------------------------------------------
【协议号 / 字段号证据】（本次全部现场复核，命令见 _selftest 输出与 remaining）

协议号（客户端 → 服务端）用 tools/_round2/_reqids.py 从**运行中客户端**
/proc/<pid>/mem dump 每条 Request* 的代码页再取 SocketRequestDynamic 的 w1 立即数：
  RequestTeamSelFinish  → 0x1c24 = 7204  body C_ChessSetTeam{1 teamId}
  RequestChessFlight    → 0x1c26 = 7206  body C_ChessFly{1 gunId,2 spotId,3 direction}
  RequestChessFlightOrMove → 0x1c2e = 7214 body C_ChessFlyOrMove{1 mode}
  RequestChessMoveDice  → 0x1c21 = 7201  body C_ChessMoveRoll（空体）
  RequestChessMove      → 0x1c22 = 7202  body C_ChessMove{1 gunId}
  RequestChessBattleStart → 0x1c2a = 7210 body C_ChessAttack{1 targetType,2 targetId}
  RequestChessBattleRoll  → 0x1c2b = 7211 body C_ChessBattleRoll（空体）
  RequestChessEndTurn     → 0x1c2c = 7212 body C_ChessEnd（空体）
  RequestGameStart      → 7213 C_ChessInit；RequestCheckRoomIsReady → 7230（空体）
  RequestCampSelFinish  → 7203 C_ChessSetCamp{1 camp}
  RequestChessChooseChip→ 7205；RequestChessUseChip→7209；RequestChessDropChip→7215
  其余：7207/7208/7220/7223/7225/7226/7227/7229/7233/7234/7235/7240/7241/7242
服务端 → 客户端：FlightChessGameNetworkController::InitResponseListeners（meta
139829，磁盘明文）→ 17201/17202/17203/17204/17205/17206/17207/17208/17209/17210/
17211/.../17233；大厅 FlightChessLobbyNetworkController（meta 142097）→ 18010/18090/…
（tools/_round2/listeners.py 直接解出，见本文件 PROTO_NAMES）。

字段号（protobuf-c# 的 *FieldNumber 编译期常量，tools/_round2/dumpmsg.py 读出）：
  S_ChessInitInfo{1 UserList,2 RandomEnemyList,3 CampSkillInfo map<int,int>,4 MissionId}
  S_UserInfo{1 uid u64,2 name str,3 order i32,4 diceNum i32,5 isRobot bool}
  S_ChessGunInfo{1 GunId,2 GunImage,3 GunType,4 Skin,5 SkillChipId,6 ChipId,7 uid u64,
                 8 Direction,9 Hp,10 Power,11 MaxHp,12 Armor,13 AttackTimes,
                 14 AttackRange,15 Ap,16 Shield,17 JumpNum}
  S_SetTeamInfo{1 uid u64,2 GunList map<int32,S_ChessGunInfo>}
  S_GameStage{1 StageId u32,2 StartTime i64,3 EndTime i64,4 CurType i32,5 CurId u64,
              6 RoundNum u32,7 OrderList rep,8 ChangeList}
  S_ChessRollResult{1 uid,2 DiceList map,3 OrderList,4 ChangeList,5 DiceListResult map}
  S_ChessGunMove{1 uid,2 type,3 gunId,4 oldSpotId,5 newSpotId,6 stepNum,7 isAtk,8 orders,9 change}
  S_ChessGunFly{1 uid,2 gunId,3 spotId,4 direction,5 orders,6 change}
  S_ChessGunBattle{1 atkType,2 atkId u64,3 atkDiceNum,4 defType,5 defId u64,6 defDiceNum,7 orders,8 change}
  S_ChessBattleRollResult{1 atkUid,2 atkDiceList,3 defUid,4 defDiceList,5 atkType,6 atkId,
                          7 defType,8 defId,9 atkResult,10 defResult,**15 orders,16 change}
  S_ChessAttackHurt{1 atkHurt,**8 defHurt**,2 defShield,3 defHp,4 endTime,5 isAgain,6 orders,7 change}
  S_ChessMoveEnd{1 chipId,2 orders,3 change}；S_ChessOrderList{**2** orders,**3** change}
  S_GameStageEnd{1 stageId,2 orders,3 change}
  S_ChessWin{1 rank map<u64,i32>,2 orders,3 change,4 autoTime map,5 gameTime}
  S_ChessUserStatus{1 uid,2 isAi,3 isLeave,4 isExitGame}
  S_ChessSetCamp{1 uid,2 camp,3 staticChipId,4 chipId}
  S_ChessFlyEvent{1 uid,2 endTime}；S_ChessEnemyMove{1 enemyId,2 type,3 oldSpotId,4 newSpotId,
                   5 stepNum,6 direction,7 orders,8 change}
  S_ChessOrder{1 eventType,2 orderType,3 effectType,4 effectId u64,5 targetType,6 targetId u64,
               7 attrType,8 changeAttr,9 lastAttr,10 triggerSpotId,11 skillObject,12 changeAttrSign}
  S_ChessChangeList{2 activeChipChangeList,4 addBuffList,5 delBuffList,6 changeBuffList,
                    7 addCreationList,8 delCreationList,9 addEnemyList}（无 1/3）

阶段枚举 GF.FlightChess.GameStageEventType（td 16112，值取 fieldDefaultValues →
fieldAndParameterDefaultValueData 的**字节偏移**）：
  1 GameStartInit / 2 SelectCamp / 3 SelectTeam / 4 RoundStartingCardSel / 5 TurnStartPhase /
  6 PreBattleMainPhase / 7 TurnStartGoFlight / 8 MovePhase / 9 BattleSelectPhase / 10 BattlePhase /
  11 PostBattleMainPhase / 12 EndPhase / 14 MonsterMove / 15 RoundStart / 16 MonsterBattle /
  17 MonsterBattleRoll / 18 InitalGoFlight / 21 RandomAirDrop（13/19/20 缺号）

棋盘：data/stc/chess_board_spot.json（STC 5145，列 id,chess_mission_id,type,neighbor,
player_order,next_jump_airport_point,next_jump_airport_direction,axial_q,axial_r,
positive_direction,negative_direction,random_get,grow_enemy_pool,grow_enemy_pool_turn）。
mission1 = 52 点单环（本次实测：positive_direction 链走 52 步闭合），
type 枚举 GF.FlightChess.FlightSpotType{none0,CA1,DTA2,Obstacle3,Departure4}，
实测 mission1 = 40×CA + 8×DTA(带跳伞目标) + 4×Departure（每 player_order 一个）。
方向枚举 FlightSpotDirection{negative=-1,none=0,positive=1}。
"""
import argparse
import asyncio
import json
import os
import random
import struct
import sys
import threading
import time
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
STC_DIR = os.path.join(BASE, "data", "stc")


def _bind_runtime():
    global state, LOG_DIR, LOG_FILE, L1_FILE
    import state  # 单一时钟源（GF_CLIENT_NOW 测试钩子，默认关闭）
    LOG_DIR = state._runtime_path(os.path.join(BASE, "logs"))
    LOG_FILE = os.path.join(LOG_DIR, "chess_gateway.log")
    L1_FILE = state._runtime_path(os.path.join(BASE, "content", "player", "l1.json"))


# Importing the module is inert: main() may be called by an embedding test.
# A standalone server binds in main(); an embedded server binds in Gateway.

# ---------------------------------------------------------------- 协议号
P_C_VERIFY_SESSION = 6001
P_S_VERIFY_SESSION = 16001
P_C_HEARTBEAT = 5999
P_S_HEARTBEAT = 15999
P_C_RECONNECT = 6029
P_S_KICKOUT = 10000
P_C_LOBBY_CONNECT = 8150
P_S_LOBBY_CONNECT = 18150

# 大厅（FlightChessLobbyNetworkController::InitResponseListeners, meta 142097）
P_C_LOBBY_CREATE_ROOM = 8010
P_S_LOBBY_CREATE_ROOM = 18010
P_C_LOBBY_START_GAME = 8090
P_S_LOBBY_START_GAME = 18090
P_C_LOBBY_START_TUTORIAL = 8200      # 推演：RequestStartSingleGame 发它（mov w1,#0x2008）
P_S_LOBBY_START_TUTORIAL = 18200     # 客户端**没有**这个监听（listeners.py 142097 全表无 18200）

# 对局（客户端 → 服务端）
P_C_CHESS_CHECK_ROOM_READY = 7230
P_C_CHESS_INIT = 7213
P_C_CHESS_MOVE_ROLL = 7201
P_C_CHESS_MOVE = 7202
P_C_CHESS_SET_CAMP = 7203
P_C_CHESS_SET_TEAM = 7204
P_C_CHESS_FLY = 7206
P_C_CHESS_ATTACK = 7210
P_C_CHESS_BATTLE_ROLL = 7211
P_C_CHESS_END = 7212
P_C_CHESS_FLY_OR_MOVE = 7214
P_C_CHESS_WAKEUP_SUB_STAGE = 7225
# 客户端点「选择梯队」页的确定时发的预选（logcat: "try to send id: 7236(CChessPrepareSetTeam)"）
P_C_CHESS_PREPARE_SET_TEAM = 7236

# 对局（服务端 → 客户端）
P_S_CHESS_WIN = 17201
P_S_GAME_STAGE = 17202
P_S_CHESS_ROLL_RESULT = 17203
P_S_SET_TEAM_INFO = 17204
P_S_CHESS_BATTLE_ROLL_RESULT = 17205
P_S_CHESS_GUN_MOVE = 17206
P_S_CHESS_GUN_BATTLE = 17207
P_S_CHESS_INIT_INFO = 17208
P_S_CHESS_FLY_EVENT = 17209
P_S_CHESS_ENEMY_MOVE = 17210
P_S_CHESS_GUN_FLY = 17211
P_S_CHESS_SET_CAMP = 17212
P_S_CHESS_USER_STATUS = 17223
P_S_GAME_STAGE_ROOM_READY = 17224   # 就是 S_GameStage，作为「房间就绪」时空体发送
P_S_CHESS_MOVE_END = 17225
P_S_CHESS_ORDER_LIST = 17226
P_S_GAME_STAGE_END = 17221
P_S_CHESS_ATTACK_HURT = 17222

# 阶段（GameStageEventType，见文件头）
STAGE_GAME_START_INIT = 1
STAGE_SELECT_CAMP = 2
STAGE_SELECT_TEAM = 3
STAGE_ROUND_STARTING_CARD_SEL = 4
STAGE_TURN_START = 5
STAGE_PRE_BATTLE_MAIN = 6
STAGE_TURN_START_GO_FLIGHT = 7
STAGE_MOVE = 8
STAGE_BATTLE_SELECT = 9
STAGE_BATTLE = 10
STAGE_POST_BATTLE_MAIN = 11
STAGE_END = 12
STAGE_MONSTER_MOVE = 14
STAGE_ROUND_START = 15
STAGE_MONSTER_BATTLE = 16
STAGE_MONSTER_BATTLE_ROLL = 17
STAGE_INITIAL_GO_FLIGHT = 18
STAGE_RANDOM_AIR_DROP = 21

STAGE_NAMES = {
    STAGE_GAME_START_INIT: "GameStartInit", STAGE_SELECT_CAMP: "SelectCamp",
    STAGE_SELECT_TEAM: "SelectTeam", STAGE_ROUND_STARTING_CARD_SEL: "RoundStartingCardSel",
    STAGE_TURN_START: "TurnStartPhase", STAGE_PRE_BATTLE_MAIN: "PreBattleMainPhase",
    STAGE_TURN_START_GO_FLIGHT: "TurnStartGoFlight", STAGE_MOVE: "MovePhase",
    STAGE_BATTLE_SELECT: "BattleSelectPhase", STAGE_BATTLE: "BattlePhase",
    STAGE_POST_BATTLE_MAIN: "PostBattleMainPhase", STAGE_END: "EndPhase",
    STAGE_MONSTER_MOVE: "MonsterMove", STAGE_ROUND_START: "RoundStart",
    STAGE_MONSTER_BATTLE: "MonsterBattle", STAGE_MONSTER_BATTLE_ROLL: "MonsterBattleRoll",
    STAGE_INITIAL_GO_FLIGHT: "InitalGoFlight", STAGE_RANDOM_AIR_DROP: "RandomAirDrop",
}

# 棋子点位类型（FlightSpotType）
SPOT_NONE, SPOT_CA, SPOT_DTA, SPOT_OBSTACLE, SPOT_DEPARTURE = 0, 1, 2, 3, 4

PROTO_NAMES = {
    P_C_VERIFY_SESSION: "C_VerifySession", P_S_VERIFY_SESSION: "S_VerifySession",
    P_C_HEARTBEAT: "C_HeartBeat", P_S_HEARTBEAT: "S_HeartBeat",
    P_C_RECONNECT: "C_Reconnect", P_S_KICKOUT: "S_KickOut",
    P_C_LOBBY_CONNECT: "C_ChessLobbyConnect", P_S_LOBBY_CONNECT: "S_ChessLobbyConnect",
    P_C_LOBBY_CREATE_ROOM: "C_ChessLobbyCreateRoom",
    P_S_LOBBY_CREATE_ROOM: "S_ChessLobbyCreateRoom",
    P_C_LOBBY_START_GAME: "C_ChessLobbyStartGame",
    P_S_LOBBY_START_GAME: "S_ChessLobbyStartGame",
    P_C_LOBBY_START_TUTORIAL: "C_ChessLobbyStartTutorial",
    P_S_LOBBY_START_TUTORIAL: "S_ChessLobbyStartTutorial",
    P_C_CHESS_CHECK_ROOM_READY: "C_ChessCheckRoomIsReady",
    P_C_CHESS_INIT: "C_ChessInit",
    P_C_CHESS_MOVE_ROLL: "C_ChessMoveRoll",
    P_C_CHESS_MOVE: "C_ChessMove",
    P_C_CHESS_SET_CAMP: "C_ChessSetCamp",
    P_C_CHESS_SET_TEAM: "C_ChessSetTeam",
    P_C_CHESS_FLY: "C_ChessFly",
    P_C_CHESS_ATTACK: "C_ChessAttack",
    P_C_CHESS_BATTLE_ROLL: "C_ChessBattleRoll",
    P_C_CHESS_END: "C_ChessEnd",
    P_C_CHESS_FLY_OR_MOVE: "C_ChessFlyOrMove",
    P_C_CHESS_WAKEUP_SUB_STAGE: "C_ChessWakeupSubStage",
    P_C_CHESS_PREPARE_SET_TEAM: "C_ChessPrepareSetTeam",
    P_S_CHESS_WIN: "S_ChessWin",
    P_S_GAME_STAGE: "S_GameStage",
    P_S_CHESS_ROLL_RESULT: "S_ChessRollResult",
    P_S_SET_TEAM_INFO: "S_SetTeamInfo",
    P_S_CHESS_BATTLE_ROLL_RESULT: "S_ChessBattleRollResult",
    P_S_CHESS_GUN_MOVE: "S_ChessGunMove",
    P_S_CHESS_GUN_BATTLE: "S_ChessGunBattle",
    P_S_CHESS_INIT_INFO: "S_ChessInitInfo",
    P_S_CHESS_FLY_EVENT: "S_ChessFlyEvent",
    P_S_CHESS_ENEMY_MOVE: "S_ChessEnemyMove",
    P_S_CHESS_GUN_FLY: "S_ChessGunFly",
    P_S_CHESS_SET_CAMP: "S_ChessSetCamp",
    P_S_CHESS_USER_STATUS: "S_ChessUserStatus",
    P_S_GAME_STAGE_ROOM_READY: "S_GameStage(房间就绪)",
    P_S_CHESS_MOVE_END: "S_ChessMoveEnd",
    P_S_CHESS_ORDER_LIST: "S_ChessOrderList",
    P_S_GAME_STAGE_END: "S_GameStageEnd",
    P_S_CHESS_ATTACK_HURT: "S_ChessAttackHurt",
}

_log_lock = threading.Lock()


def log(msg):
    line = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    with _log_lock:
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
    print(line, flush=True)


# ---------------------------------------------------------------- protobuf 写
def pb_varint(v):
    if v < 0:
        v += 1 << 64
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def pb_tag(fn, wt):
    return pb_varint((fn << 3) | wt)


def pb_int32(fn, v):
    """proto3：0 不写（客户端读到默认 0）。"""
    return b"" if v == 0 else pb_tag(fn, 0) + pb_varint(v)


def pb_uint32(fn, v):
    return b"" if v == 0 else pb_tag(fn, 0) + pb_varint(v)


def pb_uint64(fn, v):
    return b"" if v == 0 else pb_tag(fn, 0) + pb_varint(v)


def pb_bool(fn, v):
    return b"" if not v else pb_tag(fn, 0) + b"\x01"


def pb_str(fn, s):
    if not s:
        return b""
    raw = s.encode("utf-8")
    return pb_tag(fn, 2) + pb_varint(len(raw)) + raw


def pb_msg(fn, raw):
    return pb_tag(fn, 2) + pb_varint(len(raw)) + raw


def pb_rep_msg(fn, items, enc):
    out = bytearray()
    for it in items:
        out += pb_msg(fn, enc(it))
    return bytes(out)


def pb_map_int32_int32(fn, d):
    out = bytearray()
    for k, v in d.items():
        entry = pb_int32(1, k) + pb_int32(2, v)
        out += pb_msg(fn, entry)
    return bytes(out)


def pb_map_uint64_int32(fn, d):
    out = bytearray()
    for k, v in d.items():
        entry = pb_uint64(1, k) + pb_int32(2, v)
        out += pb_msg(fn, entry)
    return bytes(out)


def pb_map_int32_msg(fn, d, enc):
    out = bytearray()
    for k, v in d.items():
        entry = pb_int32(1, k) + pb_msg(2, enc(v))
        out += pb_msg(fn, entry)
    return bytes(out)


class PBReader:
    """最小 protobuf 读取器（只解顶层字段，够解析 C→S 消息与自测断言）。"""

    def __init__(self, data):
        self.d = data
        self.i = 0

    def eof(self):
        return self.i >= len(self.d)

    def _varint(self):
        v = 0
        shift = 0
        while True:
            b = self.d[self.i]
            self.i += 1
            v |= (b & 0x7F) << shift
            shift += 7
            if not (b & 0x80):
                return v
            if shift > 63:
                raise ValueError("varint too long")

    def fields(self):
        """产出 (field_no, wire_type, value)；value：varint→int，len→bytes。"""
        while not self.eof():
            key = self._varint()
            fn, wt = key >> 3, key & 7
            if wt == 0:
                yield fn, wt, self._varint()
            elif wt == 2:
                ln = self._varint()
                raw = self.d[self.i:self.i + ln]
                self.i += ln
                yield fn, wt, raw
            elif wt == 1:
                raw = self.d[self.i:self.i + 8]
                self.i += 8
                yield fn, wt, raw
            elif wt == 5:
                raw = self.d[self.i:self.i + 4]
                self.i += 4
                yield fn, wt, raw
            else:
                raise ValueError("bad wire type %d" % wt)

    def dict(self):
        out = {}
        for fn, wt, v in self.fields():
            out[fn] = v
        return out


def pb_repeated(data, fn):
    """取某个 repeated/重复出现的字段的全部原始值（protobuf 里同名 tag 会重复出现）。"""
    return [v for f, _wt, v in PBReader(data).fields() if f == fn]


def pb_fields(data):
    """尽力解析 protobuf 顶层字段，仅用于日志（解不出就回原始 hex）。

    返回 ([(field_no, wire_type, value)], error)；wire 0=varint 1=fixed64 2=len 5=fixed32。
    """
    out = []
    try:
        for fn, wt, v in PBReader(data).fields():
            if wt == 2:
                try:
                    s = v.decode("utf-8")
                    printable = all(32 <= ord(c) < 127 or c in "\r\n\t" for c in s)
                    out.append((fn, wt, s if printable else v.hex()))
                except UnicodeDecodeError:
                    out.append((fn, wt, v.hex()))
            else:
                out.append((fn, wt, v))
    except (IndexError, ValueError) as e:
        return out, "partial(%s)" % e
    return out, None


def fmt_proto(pid, body):
    name = PROTO_NAMES.get(pid, "?")
    if pid == P_C_VERIFY_SESSION:
        return "%s(%d) %dB" % (name, pid, len(body))
    if not body:
        return "%s(%d) body=空" % (name, pid)
    fields, err = pb_fields(body)
    desc = " ".join("#%d%s=%r" % (fn, "s" if wt == 2 else "", v)
                    for fn, wt, v in fields)
    if err:
        desc += " [%s hex=%s]" % (err, body.hex())
    return "%s(%d) %dB: %s" % (name, pid, len(body), desc)


# ---------------------------------------------------------------- 帧编解码
def encode_frame(pid, body=b""):
    payload = struct.pack("<h", pid) + body
    return struct.pack("<I", len(payload)) + payload


async def read_frame(reader):
    """读一帧；返回 (pid, body) 或 None（对端关闭）。"""
    hdr = await reader.readexactly(4)
    (ln,) = struct.unpack("<I", hdr)
    if ln < 2 or ln > 1 << 22:
        raise ValueError("bad frame len %d" % ln)
    payload = await reader.readexactly(ln)
    (pid,) = struct.unpack("<h", payload[:2])
    return pid, payload[2:]


# ---------------------------------------------------------------- 服务端消息编码
def enc_user_info(u):
    """S_UserInfo{1 uid u64,2 name str,3 order i32,4 diceNum i32,5 isRobot bool}。"""
    return (pb_uint64(1, u["uid"]) + pb_str(2, u.get("name", "")) +
            pb_int32(3, u.get("order", 0)) + pb_int32(4, u.get("diceNum", 0)) +
            pb_bool(5, u.get("isRobot", False)))


def enc_chess_gun_info(g):
    """S_ChessGunInfo 1..17（字段号见文件头，uid 是 uint64，其余 int32）。"""
    return (pb_int32(1, g.get("gunId", 0)) + pb_int32(2, g.get("gunImage", 0)) +
            pb_int32(3, g.get("gunType", 0)) + pb_int32(4, g.get("skin", 0)) +
            pb_int32(5, g.get("skillChipId", 0)) + pb_int32(6, g.get("chipId", 0)) +
            pb_uint64(7, g.get("uid", 0)) + pb_int32(8, g.get("direction", 0)) +
            pb_int32(9, g.get("hp", 0)) + pb_int32(10, g.get("power", 0)) +
            pb_int32(11, g.get("maxHp", 0)) + pb_int32(12, g.get("armor", 0)) +
            pb_int32(13, g.get("attackTimes", 0)) + pb_int32(14, g.get("attackRange", 0)) +
            pb_int32(15, g.get("ap", 0)) + pb_int32(16, g.get("shield", 0)) +
            pb_int32(17, g.get("jumpNum", 0)))


def enc_chess_order(o):
    """S_ChessOrder 1..12；skillObject(11) 可省（消费点带判空）。"""
    out = (pb_int32(1, o.get("eventType", 0)) + pb_int32(2, o.get("orderType", 0)) +
           pb_int32(3, o.get("effectType", 0)) + pb_uint64(4, o.get("effectId", 0)) +
           pb_int32(5, o.get("targetType", 0)) + pb_uint64(6, o.get("targetId", 0)) +
           pb_int32(7, o.get("attrType", 0)) + pb_int32(8, o.get("changeAttr", 0)) +
           pb_int32(9, o.get("lastAttr", 0)) + pb_int32(10, o.get("triggerSpotId", 0)))
    if o.get("skillObject"):
        out += pb_msg(11, o["skillObject"])
    out += pb_bool(12, o.get("changeAttrSign", False))
    return out


def enc_change_list(cl=None):
    """S_ChessChangeList：本次实现只发空子消息（稳定做法，见文件头）。

    传 cl 时按字段号写 map；键=槽位/序号，值见各自类型。本次只用 map<int32,int32> 两列。
    """
    if not cl:
        return b""
    out = bytearray()
    if cl.get("delBuffList"):
        out += pb_map_int32_int32(5, cl["delBuffList"])
    if cl.get("delCreationList"):
        out += pb_map_int32_int32(8, cl["delCreationList"])
    return bytes(out)


def enc_orders_and_change(order_list, change=None, order_fn=7, change_fn=8):
    out = pb_rep_msg(order_fn, order_list or [], enc_chess_order)
    out += pb_msg(change_fn, enc_change_list(change))
    return out


def enc_init_info(users, mission_id, random_enemies=None, camp_skill=None):
    """S_ChessInitInfo{1 UserList,2 RandomEnemyList,3 CampSkillInfo map<int32,int32>,4 MissionId}。

    camp_skill：{campId: chipId}；实测客户端 get_chessCamp 对所有 camp_id 都报
    「不存在的camp_id」时，怀疑阵营表来自这里（见 remaining 未确认项）。
    """
    out = pb_rep_msg(1, users, enc_user_info)
    if random_enemies:
        out += pb_rep_msg(2, random_enemies,
                          lambda e: pb_int32(1, e.get("id", 0)) + pb_int32(2, e.get("spotId", 0)))
    if camp_skill:
        out += pb_map_int32_int32(3, camp_skill)
    out += pb_int32(4, mission_id)
    return out


def enc_set_team_info(uid, gun_list):
    """S_SetTeamInfo{1 uid u64, 2 GunList map<int32,S_ChessGunInfo>}。"""
    return pb_uint64(1, uid) + pb_map_int32_msg(2, gun_list, enc_chess_gun_info)


def enc_game_stage(stage_id, start_time, end_time, cur_type, cur_id, round_num,
                   orders=None, change=None):
    """S_GameStage{1 stageId u32,2 startTime i64,3 endTime i64,4 curType i32,5 curId u64,
    6 roundNum u32,7 orderList,8 changeList}。"""
    out = (pb_uint32(1, stage_id) + pb_int32(2, start_time) + pb_int32(3, end_time) +
           pb_int32(4, cur_type) + pb_uint64(5, cur_id) + pb_uint32(6, round_num))
    out += enc_orders_and_change(orders, change)
    return out


def enc_roll_result(uid, dice_list, dice_result=None, orders=None, change=None):
    """S_ChessRollResult{1 uid,2 diceList map,3 orderList,4 changeList,5 diceListResult map}。"""
    out = pb_uint64(1, uid) + pb_map_int32_int32(2, dice_list)
    out += enc_orders_and_change(orders, change, order_fn=3, change_fn=4)
    out += pb_map_int32_int32(5, dice_result if dice_result is not None else dice_list)
    return out


def enc_gun_move(uid, gtype, gun_id, old_spot, new_spot, step_num, is_atk,
                 orders=None, change=None):
    """S_ChessGunMove{1 uid,2 type,3 gunId,4 oldSpotId,5 newSpotId,6 stepNum,7 isAtk,8,9}。"""
    out = (pb_uint64(1, uid) + pb_int32(2, gtype) + pb_int32(3, gun_id) +
           pb_int32(4, old_spot) + pb_int32(5, new_spot) + pb_int32(6, step_num) +
           pb_bool(7, is_atk))
    out += enc_orders_and_change(orders, change, order_fn=8, change_fn=9)
    return out


def enc_gun_fly(uid, gun_id, spot_id, direction, orders=None, change=None):
    """S_ChessGunFly{1 uid,2 gunId,3 spotId,4 direction,5 orderList,6 changeList}。"""
    out = (pb_uint64(1, uid) + pb_int32(2, gun_id) + pb_int32(3, spot_id) +
           pb_int32(4, direction))
    out += enc_orders_and_change(orders, change, order_fn=5, change_fn=6)
    return out


def enc_gun_battle(atk_type, atk_id, atk_dice, def_type, def_id, def_dice,
                   orders=None, change=None):
    """S_ChessGunBattle{1 atkType,2 atkId u64,3 atkDiceNum,4 defType,5 defId u64,
    6 defDiceNum,7 orderList,8 changeList}。"""
    out = (pb_int32(1, atk_type) + pb_uint64(2, atk_id) + pb_int32(3, atk_dice) +
           pb_int32(4, def_type) + pb_uint64(5, def_id) + pb_int32(6, def_dice))
    out += enc_orders_and_change(orders, change)
    return out


def enc_battle_roll_result(atk_uid, atk_dice, def_uid, def_dice, atk_type, atk_id,
                           def_type, def_id, atk_result, def_result,
                           orders=None, change=None):
    """S_ChessBattleRollResult 1..10 + **15/16**（11–14 不存在）。"""
    out = (pb_uint64(1, atk_uid) + pb_map_int32_int32(2, atk_dice) +
           pb_uint64(3, def_uid) + pb_map_int32_int32(4, def_dice) +
           pb_int32(5, atk_type) + pb_uint64(6, atk_id) + pb_int32(7, def_type) +
           pb_uint64(8, def_id) + pb_map_int32_int32(9, atk_result) +
           pb_map_int32_int32(10, def_result))
    out += enc_orders_and_change(orders, change, order_fn=15, change_fn=16)
    return out


def enc_attack_hurt(atk_hurt, def_hurt, def_shield, def_hp, end_time, is_again,
                    orders=None, change=None):
    """S_ChessAttackHurt{1 atkHurt, **8 defHurt**, 2 defShield, 3 defHp, 4 endTime,
    5 isAgain, 6 orderList, 7 changeList}（按字段号升序写）。"""
    out = pb_int32(1, atk_hurt) + pb_int32(2, def_shield) + pb_int32(3, def_hp) + \
        pb_int32(4, end_time) + pb_bool(5, is_again) + pb_int32(8, def_hurt)
    out += enc_orders_and_change(orders, change, order_fn=6, change_fn=7)
    return out


def enc_move_end(chip_id=0, orders=None, change=None):
    """S_ChessMoveEnd{1 chipId,2 orderList,3 changeList}。"""
    out = pb_int32(1, chip_id)
    out += enc_orders_and_change(orders, change, order_fn=2, change_fn=3)
    return out


def enc_order_list(orders=None, change=None):
    """S_ChessOrderList{**2** orderList, **3** changeList}（无 field 1）。"""
    out = pb_rep_msg(2, orders or [], enc_chess_order)
    out += pb_msg(3, enc_change_list(change))
    return out


def enc_stage_end(stage_id, orders=None, change=None):
    """S_GameStageEnd{1 stageId u32,2 orderList,3 changeList}。"""
    out = pb_uint32(1, stage_id)
    out += enc_orders_and_change(orders, change, order_fn=2, change_fn=3)
    return out


def enc_win(rank, auto_time=None, game_time=0, orders=None, change=None):
    """S_ChessWin{1 rank map<u64,i32>,2 orderList,3 changeList,4 autoTime map,5 gameTime}。"""
    out = pb_map_uint64_int32(1, rank)
    out += enc_orders_and_change(orders, change, order_fn=2, change_fn=3)
    out += pb_map_uint64_int32(4, auto_time or {})
    out += pb_int32(5, game_time)
    return out


def enc_user_status(uid, is_ai=False, is_leave=False, is_exit=False):
    """S_ChessUserStatus{1 uid u64,2 isAi,3 isLeave,4 isExitGame}。"""
    return (pb_uint64(1, uid) + pb_bool(2, is_ai) + pb_bool(3, is_leave) +
            pb_bool(4, is_exit))


def enc_set_camp(uid, camp, static_chip_id=0, chip_id=0):
    """S_ChessSetCamp{1 uid u64,2 camp,3 staticChipId,4 chipId}。"""
    return (pb_uint64(1, uid) + pb_int32(2, camp) + pb_int32(3, static_chip_id) +
            pb_int32(4, chip_id))


def enc_fly_event(uid, end_time):
    """S_ChessFlyEvent{1 uid u64,2 endTime}。"""
    return pb_uint64(1, uid) + pb_int32(2, end_time)


def enc_enemy_move(enemy_id, mtype, old_spot, new_spot, step_num, direction,
                   orders=None, change=None):
    """S_ChessEnemyMove{1 enemyId,2 type,3 oldSpotId,4 newSpotId,5 stepNum,6 direction,7,8}。"""
    out = (pb_int32(1, enemy_id) + pb_int32(2, mtype) + pb_int32(3, old_spot) +
           pb_int32(4, new_spot) + pb_int32(5, step_num) + pb_int32(6, direction))
    out += enc_orders_and_change(orders, change)
    return out


def enc_lobby_create_room(room_id):
    """S_ChessLobbyCreateRoom{1 roomId}。"""
    return pb_int32(1, room_id)


def enc_lobby_start_game(mission_id):
    """S_ChessLobbyStartGame{1 missionId}。"""
    return pb_int32(1, mission_id)


# ---------------------------------------------------------------- 客户端消息解码
def dec_verify_session(body):
    """C_VerifySession{1 uid u64, 2 sessionKey str}。"""
    d = PBReader(body).dict()
    uid = d.get(1)
    key = d.get(2)
    if isinstance(key, bytes):
        try:
            key = key.decode("utf-8")
        except UnicodeDecodeError:
            key = key.hex()
    return uid, key


def dec_create_room(body):
    """C_ChessLobbyCreateRoom{1 crewMode,2 userNum,3 joinLimit,4 missionId,5 mapId,6 isRandomMission}。"""
    d = PBReader(body).dict()
    return {
        "crewMode": d.get(1, 0),
        "userNum": d.get(2, 0),
        "joinLimit": d.get(3, 0),
        "missionId": d.get(4, 0),
        "mapId": d.get(5, 0),
        "isRandomMission": bool(d.get(6, 0)),
    }


def dec_int_field(body, fn, default=0):
    for f, _wt, v in PBReader(body).fields():
        if f == fn:
            return v
    return default


# ---------------------------------------------------------------- 静态表（mtime 热加载）
_TABLE_CACHE = {}
_L1_CACHE = {}


def stc(name):
    """读 data/stc/<name>.json（mtime 热加载）。表格式同 gfserver：{rows: [[...]]}。"""
    path = os.path.join(STC_DIR, name + ".json")
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return None
    hit = _TABLE_CACHE.get(name)
    if hit and hit[0] == mt:
        return hit[1]
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    _TABLE_CACHE[name] = (mt, data)
    return data


def stc_rows(name):
    t = stc(name)
    return (t or {}).get("rows") or []


def cfg_int(key, default=0):
    """chess_game_config(5146)：id,parameter_name,parameter_type,parameter_value。"""
    for r in stc_rows("chess_game_config"):
        if len(r) >= 4 and r[1] == key:
            try:
                return int(str(r[3]).split(",")[0])
            except ValueError:
                return default
    return default


def cfg_str(key, default=""):
    for r in stc_rows("chess_game_config"):
        if len(r) >= 4 and r[1] == key:
            return str(r[3])
    return default


# ------------------------------------------- 17204 编队数据源（棋子可见性的关键）
def l1_player():
    """content/player/l1.json（mtime 热加载，口径与 handlers.py:28 一致）。

    读不到/解析失败一律返回 {}（编队有默认兜底，不能因为玩家文件把网关搞崩）。
    """
    try:
        mt = os.path.getmtime(L1_FILE)
    except OSError:
        return {}
    hit = _L1_CACHE.get("l1")
    if hit and hit[0] == mt:
        return hit[1]
    try:
        with open(L1_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    _L1_CACHE["l1"] = (mt, data)
    return data


# ------------------------------------------- 任务进度（对局结束记 chess）
QUEST_PROGRESS_KEY = "quest_progress"
# --selftest 离线自测标记：模拟局会走 finish()，不能再把「兵棋对局」记进
# 真实 content/player/l1.json（门禁每次跑 selftest 都会 +2，导致刚构建的
# APK 与仓库源 l1.json 立即不一致）。生产路径（不带 --selftest）保持写。
_SELFTEST_MODE = False


def _bj_day_start(ts):
    """北京时间当天 00:00 的时间戳（与 handlers._bj_day_start 同式）。"""
    return ((int(ts) + 8 * 3600) // 86400) * 86400 - 8 * 3600


def _quest_period_ends(now):
    """(今日结束, 本周结束) 的 epoch 秒（北京时间周一 00:00 换周）。

    与 handlers._quest_period_ends 逐行同式——两处必须一致，否则网关写下的
    day/week 会被服务端读侧判成「跨周期」而整桶作废。
    """
    day_start = _bj_day_start(now)
    day_end = day_start + 86400
    days = (now + 8 * 3600) // 86400          # 1970-01-01 是周四
    week_end = day_end + (6 - (days + 3) % 7) * 86400
    return day_end, week_end


def _quest_tick_local(*keys, n=1):
    """给 L1 的 quest_progress 记账（与 handlers._quest_tick 同形状）。

    只做「写」这一半：跨日/跨周时整桶重置（与 handlers 的写侧口径一致），
    然后把每个 key 同时加进 daily 与 weekly 两个桶。

    --selftest 离线自测下直接返回 []，不写真实 L1（见 _SELFTEST_MODE）。
    """
    if _SELFTEST_MODE:
        log("selftest: 跳过 quest_progress 记账（不写真实 l1.json）")
        return []
    now = state.now()
    day_end, week_end = _quest_period_ends(now)

    def apply(d):
        rec = d.get(QUEST_PROGRESS_KEY)
        if not isinstance(rec, dict):
            rec = d[QUEST_PROGRESS_KEY] = {}
        try:
            if int(rec.get("day") or 0) != int(day_end):
                raise ValueError
        except (TypeError, ValueError):
            rec["day"] = int(day_end)
            rec["daily"] = {}
        try:
            if int(rec.get("week") or 0) != int(week_end):
                raise ValueError
        except (TypeError, ValueError):
            rec["week"] = int(week_end)
            rec["weekly"] = {}
        hit = []
        for key in keys:
            key = str(key or "").strip()
            if not key:
                continue
            for bucket in ("daily", "weekly"):
                b = rec.get(bucket)
                if not isinstance(b, dict):
                    b = rec[bucket] = {}
                try:
                    cur = int(b.get(key) or 0)
                except (TypeError, ValueError):
                    cur = 0
                b[key] = cur + int(n)
            hit.append(key)
        return hit

    return state.mutate(apply, "quest: chess 对局结束")


def player_gun_ids():
    """玩家实际持有的枪 id（l1.json → gun_with_user_info[*].gun_id），升序去重。

    2026-10-14 实测：282 个 id **全部**能在 STC 5005 里命中（含 1..6，不含 7/8）
    —— 所以「玩家持枪」这条链上的 id 天生就是客户端 get_gunInfo 能查到的键。
    """
    d = l1_player()
    rows = d.get("gun_with_user_info") if isinstance(d, dict) else None
    ids = set()
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        try:
            ids.add(int(r.get("gun_id")))
        except (TypeError, ValueError):
            continue
    return sorted(ids)


def guninfo_ids():
    """STC 5005 枪表的 id 集合（= 客户端 GameData.tBaseDatas<GunInfo> 的同源表）。

    为什么关键：S_ChessGunInfo.GunImage 是客户端 PlayerChessData.get_gunInfo
    的查表键，**表里没有 0**（运行内存实测 675 条、键范围 1..90001）→ GunImage=0
    时 get_Item 返回 null → PlayerChessData.get_code 内联判空抛 NRE → 棋子全建不出来。
    """
    out = set()
    for r in stc_rows("5005"):
        try:
            out.add(int(r[0]))
        except (ValueError, TypeError, IndexError):
            continue
    return out


def gun_type_of_id(gid, default=1):
    """5005 第 10 列枪种（1..6）；查不到/越界时返回 default（夹到 1..6）。"""
    for r in stc_rows("5005"):
        try:
            if int(r[0]) == int(gid):
                t = int(r[9])
                if 1 <= t <= 6:
                    return t
                break
        except (ValueError, TypeError, IndexError):
            continue
    return max(1, min(6, default))


def camp_chip_map():
    """阵营芯片 id：{campId: chipId}。

    实测链路：S_ChessSetCamp.staticChipId=0 → 客户端 FlightChessCamp.SetChessChipData
    → FlightChessChip..ctor(GetChipInfo(0)=null) 每局 4 次 NRE。芯片表 5139 里
    第 4 列（下标 3）是 groupId，而 5135.camp_skill 就是那个 groupId
    （camp1=303→chip 30301、camp2=302→30201、camp3=305→30501、camp4=304→30401）。
    """
    skill_to_chip = {}
    for r in stc_rows("chess_chip"):
        if len(r) >= 4:
            try:
                skill_to_chip.setdefault(int(r[3]), int(r[0]))
            except (ValueError, IndexError):
                pass
    out = {}
    for r in stc_rows("chess_camp_type"):
        if len(r) >= 4:
            try:
                out[int(r[0])] = skill_to_chip.get(int(str(r[3]).split(",")[0]), 0)
            except ValueError:
                pass
    return out


def chip_id_list():
    """5139 chess_chip：默认芯片 id 池。

    实测：S_ChessGunInfo.SkillChipId=0 会让客户端 PlayerChessData.SetChessChipData
    → FlightChessChip..ctor(GetChipInfo(0)=null) 抛 NRE（logcat 实证），所以必须给表里存在的 id。
    """
    ids = []
    for r in stc_rows("chess_chip"):
        try:
            ids.append(int(r[0]))
        except (ValueError, IndexError):
            pass
    return ids or [10101]


def camp_skill_map():
    """chess_camp_type(5135)：id, name, des, camp_skill, passive_skill, color, code
    → {campId: camp_skill}（camp_skill 列是第一个技能 id，如 303/302/305/304）。"""
    out = {}
    for r in stc_rows("chess_camp_type"):
        if len(r) >= 4:
            try:
                out[int(r[0])] = int(str(r[3]).split(",")[0])
            except ValueError:
                pass
    return out


# ---------------------------------------------------------------- 棋盘模型
class ChessBoard:
    """STC 5145 的 mission 子图：单环 + 每点 positive/negative 两个邻居 + 跳伞目标。

    neighbor 是 'q,r;q,r'（轴向坐标），[0]=negative_direction、[1]=positive_direction；
    axial_coordinator_q/r 是点自己的坐标 —— 本次实测 mission1 的 104 条邻居坐标
    全部能在表内命中（点环：positive 链走 52 步回到起点）。
    """

    def __init__(self, mission_id):
        self.mission_id = mission_id
        self.spots = {}          # sid -> dict
        rows = [r for r in stc_rows("chess_board_spot") if len(r) >= 14 and r[1] == mission_id]
        if not rows:
            raise ValueError("chess_board_spot 里没有 mission %d 的点位" % mission_id)
        for r in rows:
            sid = int(r[0])
            q, rr = int(r[7]), int(r[8])
            self.spots[sid] = {
                "sid": sid, "type": int(r[2]), "order": int(r[4]),
                "q": q, "r": rr, "pos": str(r[9]), "neg": str(r[10]),
                "jump": str(r[5] or ""), "jump_dir": int(r[6]),
            }
        self.by_coord = {(s["q"], s["r"]): s["sid"] for s in self.spots.values()}
        # 环：从任一 Departure 出发沿 positive 走
        start = None
        for s in self.spots.values():
            if s["type"] == SPOT_DEPARTURE:
                start = s["sid"]
                break
        if start is None:
            start = sorted(self.spots)[0]
        self.ring = []
        cur = start
        for _ in range(len(self.spots) + 2):
            self.ring.append(cur)
            nxt = self.next_sid(cur, 1)
            if nxt is None:
                break
            cur = nxt
            if cur == start:
                break
        self.ring_index = {sid: i for i, sid in enumerate(self.ring)}
        self.departures = {}
        for s in self.spots.values():
            if s["type"] == SPOT_DEPARTURE:
                self.departures[s["order"]] = s["sid"]

    def _coord_of_dir(self, sid, direction):
        s = self.spots.get(sid)
        if not s:
            return None
        return s["pos"] if direction > 0 else s["neg"]

    def next_sid(self, sid, direction):
        """沿 direction(±1) 走一步；返回下一点位 id（环上必存在）。"""
        coord = self._coord_of_dir(sid, direction)
        if not coord:
            return None
        try:
            q, r = coord.split(",")
            return self.by_coord.get((int(q), int(r)))
        except ValueError:
            return None

    def advance(self, sid, steps, direction=1):
        """走 steps 步（沿环）；返回 (终点 sid, 实际步数)。"""
        cur = sid
        done = 0
        for _ in range(steps):
            nxt = self.next_sid(cur, direction)
            if nxt is None:
                break
            cur = nxt
            done += 1
        return cur, done

    def jump_of(self, sid):
        """落点若是 DTA（跳伞点），返回 (目标 sid, 方向)；否则 None。"""
        s = self.spots.get(sid)
        if not s or not s["jump"]:
            return None
        try:
            q, r = s["jump"].split(",")
            tgt = self.by_coord.get((int(q), int(r)))
        except ValueError:
            return None
        if tgt is None:
            return None
        return tgt, (s["jump_dir"] or 1)

    def departure_of(self, order):
        return self.departures.get(order)


# ---------------------------------------------------------------- 对局引擎
class Gun:
    """S_ChessGunInfo 的服务端镜像。"""

    def __init__(self, uid, member_id, gun_id, gun_type, spot_id, order,
                 skill_chip_id=0, gun_image=None):
        self.uid = uid
        self.member_id = member_id          # 队伍槽位（S_SetTeamInfo.gunList 的键）
        self.gun_id = gun_id
        # GunImage = 客户端 PlayerChessData.get_gunInfo 的查表键（STC 5005，无 0 键）。
        # 恒 0 会让 PlayerChessData.get_code 内联判空抛 NRE → 整盘棋子都建不出来
        # （2026-10-14 根因）。默认取枪 id（必落在 5005 内）。
        self.gun_image = gun_id if gun_image is None else gun_image
        self.gun_type = gun_type
        self.spot_id = spot_id
        self.order = order
        self.skill_chip_id = skill_chip_id  # 必须是 5139 里存在的 id（否则客户端 NRE）
        self.chip_id = 0
        self.hp = 100
        self.max_hp = 100
        self.power = 20
        self.armor = 0
        self.shield = 0
        self.ap = 0
        self.alive = True
        self.direction = 1
        self.move_count = 0
        # 是否已“上阵”（被摆到棋盘点位上）。17204 成员数据里没有点位字段，客户端只凭
        # 17206 知道棋子的位置；未上阵的棋子停在“基地”，界面显示「已上阵 0/N」。
        self.placed = False

    def to_info(self):
        return {
            "gunId": self.gun_id, "gunImage": self.gun_image,
            "gunType": self.gun_type, "skin": 0,
            "skillChipId": self.skill_chip_id, "chipId": self.chip_id, "uid": self.uid,
            "direction": self.direction,
            "hp": self.hp, "power": self.power, "maxHp": self.max_hp, "armor": self.armor,
            "attackTimes": 1, "attackRange": 1, "ap": self.ap, "shield": self.shield,
            "jumpNum": 0,
        }


class PlayerState:
    def __init__(self, uid, order, is_robot, name, board):
        self.uid = uid
        self.order = order
        self.is_robot = is_robot
        self.name = name
        self.guns = []
        self.score = 0
        self.laps = 0
        self.kills = 0
        self.surrendered = False
        self.team_sent = False        # 17204 每局只发一次（重复发会让客户端「数据中存在重复id」）
        dep = board.departure_of(order)
        if dep is None:
            dep = board.ring[0] if board.ring else 0
        self.departure = dep

    @property
    def alive_guns(self):
        return [g for g in self.guns if g.alive]

    def guns_at(self, spot_id):
        return [g for g in self.alive_guns if g.spot_id == spot_id]


class ChessRoom:
    """一局兵棋：1 真人 + 3 机器人（按 chess_member_num/排位表）。

    服务端驱动 = 阶段机（17202）+ 对局消息（17203/17206/17207/17205/17222/17225/…）。
    机器人（S_UserInfo.isRobot=true / S_ChessUserStatus.isAi=true）走**与真人完全相同的
    消息语义**：引擎只负责产生同一批 S 消息，差别仅在于决策来源（AI 还是 7201/7202…）。
    """

    def __init__(self, room_id, mission_id, tick=1.0, turn_timeout=8.0, max_rounds=10,
                 seed=None, speed=1.0, settle=None):
        self.settle = _quest_tick_local if settle is None else settle
        self.room_id = room_id
        self.mission_id = mission_id
        self.tick = tick
        self.turn_timeout = turn_timeout
        # speed<1 = 供离线自测整体加速（实机 1.0，等待时长按 5146 表）
        self.speed = speed
        self.max_rounds = max_rounds
        self.rng = random.Random(seed) if seed is not None else random.SystemRandom()
        self.board = ChessBoard(mission_id)
        self.players = []
        self.sessions = {}          # uid -> Session（真人的连接）
        self.events = asyncio.Queue()
        self.task = None
        self.finished = False
        self.started = False
        self.winner = None
        self.log_lines = []
        self.goal_point = cfg_int("chess_goal_point", 5) or 5
        self.member_num = cfg_int("chess_member_num", 8) or 8
        self.turn_no = 0

    # ---------- 等待时长（5146 chess_game_config，实机客户端要人点，必须给够）
    def t_cfg(self, key, default, cap):
        """按 5146 取值，但压一个上限：验收要求「一局能在 10 分钟内打完」。

        4 人 × 10 回合下，只要 turn_end/roll 用表值（30/30s），光等待就 >20 分钟，
        所以这里对每个阶段压到 cap 秒（cap 已按客户端倒计时可读性选过）。
        """
        v = cfg_int(key, default) or default
        return max(1.0, min(cap * self.speed, v * self.speed))

    def t_camp(self):
        return self.t_cfg("chess_set_camp_time", 45, 30)

    def t_team(self):
        return self.t_cfg("chess_set_team_time", 15, 12)

    def t_roll(self):
        return self.t_cfg("chess_move_time", 30, 15)

    def t_move(self):
        # 真机联调探针：GF_CHESS_MOVE_WAIT=<秒> 覆盖真人回合的等棋子时长（不设=原口径）
        over = os.environ.get("GF_CHESS_MOVE_WAIT")
        if over:
            try:
                return max(1.0, float(over))
            except ValueError:
                pass
        return self.t_cfg("chess_player_action_time", 60, 15)

    def t_end(self):
        return self.t_cfg("chess_player_end_time", 30, 6)

    # ---------- 日志
    def say(self, msg):
        self.log_lines.append(msg)
        log("[room %d] %s" % (self.room_id, msg))

    # ---------- 建局
    def setup(self, human_uid, human_name="", human_num=4):
        """1 真人 + (human_num-1) 机器人；order 用棋盘表的 player_order（1..4）。

        编队来源（2026-10-14 修「棋子不可见」）：
          · 真人 → 玩家实际持有的枪（l1.json，全是 5005 内合法 id；不足 8 把再拿
            5146 default_gun 补）；
          · 机器人 → 5146 default_gun 的 6 组（1..8 / 16..23 / 34..41 / 54..62 /
            75,77..84 / 151..158，每组 8 把同枪种）。
        GunId 同时是客户端 tBaseDatas 的**全批去重键**（= GunImage 的查表键），
        所以 4×8 个枪 id 必须全局唯一——历史事故：「4 人都用 1..8」直接抛
        「Exception: 数据中存在重复id！1」，这里用 used 集合强制唯一。
        """
        n = max(2, min(4, human_num or 4))
        bot_base = 910000000
        self.players.append(PlayerState(human_uid, 1, False, human_name or "指挥官", self.board))
        for i in range(1, n):
            self.players.append(PlayerState(bot_base + i, i + 1, True,
                                            "AI-%d" % i, self.board))
        chips = chip_id_list()
        used = set()
        for p in self.players:
            gids = self._team_gun_ids(p, used)
            used.update(gids)
            for slot, gid in enumerate(gids):
                gun = Gun(p.uid, slot + 1, gid, gun_type_of_id(gid, self._gun_type_of(slot)),
                          p.departure, p.order,
                          skill_chip_id=chips[slot % len(chips)])
                p.guns.append(gun)
            self.say("编队 %s：%s" % (p.uid, [g.gun_id for g in p.guns]))

    def _team_gun_ids(self, p, used):
        """给一名玩家挑 member_num 个枪 id：8 个互不相同，且与 used（前面玩家）不撞。

        优先级：玩家持枪（仅真人）→ 5146 default_gun → 5005 全表（极限兜底）。
        只接受 5005 里存在的 id（读不到表就不筛，保持旧行为）。
        """
        n = self.member_num
        valid = guninfo_ids()
        pool = [] if p.is_robot else player_gun_ids()
        pool = pool + self._default_gun_ids()
        out = []
        for gid in pool:
            if len(out) >= n:
                break
            if gid in used or gid in out:
                continue
            if valid and gid not in valid:
                continue
            out.append(gid)
        if len(out) < n:
            for gid in sorted(valid):
                if len(out) >= n:
                    break
                if gid not in used and gid not in out:
                    out.append(gid)
        return out

    def _default_gun_ids(self):
        """5146 default_gun = '1:0,2:0,…'（6 枪种 × 8 槽，共 48 个 id）。"""
        raw = cfg_str("default_gun")
        ids = []
        for part in raw.split(","):
            head = part.split(":")[0].strip()
            if head:
                try:
                    ids.append(int(head))
                except ValueError:
                    pass
        return ids or [1, 2, 3, 4, 5, 6, 7, 8]

    @staticmethod
    def _gun_type_of(idx):
        """default_gun 的全局下标 → 枪种 1..6（每 8 个一组）。

        只当枪种兜底用：正常路径走 gun_type_of_id()（5005 第 10 列）。
        """
        return min(6, max(1, idx // 8 + 1))

    # ---------- 发送
    def broadcast(self, pid, body=b"", include_human=True):
        for uid, sess in list(self.sessions.items()):
            if not sess.alive:
                continue
            sess.send(pid, body)
        if not include_human or not self.sessions:
            log("[room %d] (无连接) %s" % (self.room_id, fmt_proto(pid, body)))

    # ---------- 消息
    def user_list(self):
        return [{"uid": p.uid, "name": p.name, "order": p.order,
                 "diceNum": 1, "isRobot": p.is_robot} for p in self.players]

    def send_init_info(self):
        self.broadcast(P_S_CHESS_INIT_INFO,
                       enc_init_info(self.user_list(), self.mission_id,
                                     camp_skill=camp_skill_map()))

    def send_all_teams(self):
        """7213 时只先发**机器人**的队伍。

        真人的 17204 必须等它在「选择梯队」页点确定（7204/7236）再发：
        验收实测 logcat/日志——客户端这个模态要的是「点确定后收到的那一份 17204」，
        提前发过一次（去重拦住第二次）会让弹层永远关不掉。机器人不会点确定，所以先发。
        """
        for p in self.players:
            if p.is_robot:
                self.send_team(p)

    def send_team(self, p):
        """发 17204，**每局每人只发一次**。

        实测：同一份 gunList 发两次（7213 初始化一次 + 选人阶段一次）会让客户端建棋子时抛
        「Exception: 数据中存在重复id！1 / ！16」，紧接着「选择梯队」模态关不掉（logcat 实证）。
        """
        if p.team_sent:
            self.say("17204 去重：%s 本局已发过 → 跳过" % (p.uid,))
            return
        p.team_sent = True
        gun_map = {g.member_id: g.to_info() for g in p.guns if g.alive}
        self.broadcast(P_S_SET_TEAM_INFO, enc_set_team_info(p.uid, gun_map))

    def player_of(self, uid):
        for p in self.players:
            if p.uid == uid:
                return p
        return None

    def send_stage(self, stage_id, cur=None, round_num=1, span=0):
        now = state.now()
        # curType 实测：客户端 FlightChessGamePhase.get_player(playerId, type) 对
        # 「真人 uid + type=0」一律打「找不到阶段玩家」，而机器人（type=1）能解析，
        # 所以这里统一发 1（真/假身份由 uid 区分；见 remaining 未确认项）。
        self.broadcast(P_S_GAME_STAGE,
                       enc_game_stage(stage_id, now, now + span,
                                      1 if cur else 0,
                                      cur.uid if cur else 0, round_num))
        self.say("阶段 %d %s%s" % (stage_id, STAGE_NAMES.get(stage_id, "?"),
                                   (" cur=%s" % (cur.uid if cur else "-"))))

    # ---------- 事件（来自真人连接）
    def client_event(self, uid, kind, payload=None):
        self.events.put_nowait((uid, kind, payload))

    async def wait_event(self, kinds, timeout=None):
        """等真人的某类事件；超时返回 None（由调用方兜底自动行动）。"""
        try:
            while True:
                uid, kind, payload = await asyncio.wait_for(
                    self.events.get(), timeout=timeout)
                if kind in kinds:
                    return uid, kind, payload
                self.say("忽略事件 %s（等待 %s）"
                         % (kind, ",".join(str(k) for k in sorted(kinds))))
        except asyncio.TimeoutError:
            return None

    # ---------- 行动
    def _spots_free_of_friend(self, p, sid):
        for other in p.guns_at(sid):
            return False
        return True

    def roll_dice(self):
        return self.rng.randint(1, 6)

    def resolve_move(self, p, gun, steps, direction=1):
        """沿环走 steps 步（含跳伞点自动转移），广播 17206，必要时开战。

        返回 (new_sid, is_atk, target)。
        """
        old = gun.spot_id
        new, done = self.board.advance(old, steps, direction)
        jump = self.board.jump_of(new)
        if jump:
            tgt, jdir = jump
            self.say("棋子 %d 落在跳伞点 %d → 转移到 %d（方向 %d）"
                     % (gun.gun_id, new, tgt, jdir))
            new = tgt
        enemy, enemy_p = self.find_enemy_at(p, new, include_neighbors=True)
        is_atk = enemy is not None
        gun.spot_id = new
        gun.move_count += 1
        gun.placed = True
        # 绕圈计分（假设：走过自己的出发点即 +1 laps；见 remaining）
        if old != new and self.board.ring_index.get(new, -1) == self.board.ring_index.get(p.departure, -2):
            p.laps += 1
            p.score += 1
            self.say("玩家 %s 绕行一圈，laps=%d score=%d" % (p.uid, p.laps, p.score))
        # 17206.Type（字段2）是客户端的分派键：OnGetResponseChessMove(VA 0x34f5eac)
        # 逐值比较——1=自己棋子 DoChessGameActionChessMove(isEnemy=0)、2=敌方棋子
        # (isEnemy=1)、5=跳伞 DoChessGameActionChessJump，**其它值整条消息被丢弃**
        # （棋子不动、也不出现在棋盘上）。老实现发的是 p.order(1..4)，于是 order 3/4
        # 的机器人走子被客户端完全忽略（返修定位，2026-10-14）。
        mtype = 2 if p.is_robot else 1
        self.broadcast(P_S_CHESS_GUN_MOVE,
                       enc_gun_move(p.uid, mtype, gun.gun_id, old, new, done, is_atk))
        self.say("移动：player=%s gun=%d %d→%d step=%d atk=%s"
                 % (p.uid, gun.gun_id, old, new, done, is_atk))
        return new, is_atk, (enemy, enemy_p) if enemy else None

    def find_enemy_at(self, p, sid, include_neighbors=False):
        """落点上是否有敌方棋子；include_neighbors=True 时连相邻点一起找。

        原始需求是「相邻则攻击」，而 4 个玩家的 8 个棋子都从各自出发点起步、同向同速，
        只判「同点」的话实测整局 0 次攻击（独立验收员：4 回合 atk 全 False）。
        """
        spots = [sid]
        if include_neighbors:
            for d in (1, -1):
                nb = self.board.next_sid(sid, d)
                if nb is not None:
                    spots.append(nb)
        for other in self.players:
            if other.uid == p.uid or other.surrendered:
                continue
            for s in spots:
                for g in other.guns_at(s):
                    return g, other
        return None, None

    def resolve_battle(self, atk_p, atk_gun, def_p, def_gun):
        """战斗：17207 开场 → 17205 掷骰 → 17222 伤害。服务端算完直接给结果。"""
        atk_dice = self.roll_dice()
        def_dice = self.roll_dice()
        self.broadcast(P_S_CHESS_GUN_BATTLE,
                       enc_gun_battle(0, atk_gun.gun_id, atk_dice, 0, def_gun.gun_id, def_dice))
        self.broadcast(P_S_CHESS_BATTLE_ROLL_RESULT,
                       enc_battle_roll_result(atk_p.uid, {0: atk_dice}, def_p.uid, {0: def_dice},
                                              0, atk_gun.gun_id, 0, def_gun.gun_id,
                                              {0: atk_dice}, {0: def_dice}))
        hurt = max(1, atk_gun.power - def_gun.armor)
        def_gun.hp -= hurt
        atk_hurt = 0
        if def_gun.hp <= 0:
            def_gun.hp = 0
            def_gun.alive = False
            atk_p.kills += 1
            self.say("战斗：%s 的 gun=%d 击毁 %s 的 gun=%d（hurt=%d）"
                     % (atk_p.uid, atk_gun.gun_id, def_p.uid, def_gun.gun_id, hurt))
        self.broadcast(P_S_CHESS_ATTACK_HURT,
                       enc_attack_hurt(atk_hurt, hurt, def_gun.shield, def_gun.hp,
                                       int(state.now()), False))
        return hurt

    # ---------- AI
    def ai_choose_gun(self, p, dice):
        """简单启发：优先「走 dice 步后落点无己方棋子、落点或邻点有敌人、且自己少动过」的棋子。

        少动优先是实测需要：8 个棋子都摆在出发点，若每回合都动同一个，其余永远不动、
        全队挤成一团，4 个玩家彼此碰不到面（验收实测整局 0 攻击）。
        """
        best = None
        best_score = -99
        for g in p.alive_guns:
            new, _ = self.board.advance(g.spot_id, dice, 1)
            jump = self.board.jump_of(new)
            if jump:
                new = jump[0]
            sc = 0
            if not self._spots_free_of_friend(p, new):
                sc -= 5
            enemy, _ep = self.find_enemy_at(p, new, include_neighbors=True)
            if enemy:
                sc += 3
            sc += max(0, 3 - g.move_count)      # 把 8 个棋子铺开
            if sc > best_score:
                best_score = sc
                best = g
        return best or (p.alive_guns[0] if p.alive_guns else None)

    async def wait_human_pick(self, p, timeout):
        """等真人选棋子：7214（走/飞选择）**不算结束**，继续等 7202/7206 里的 gunId。

        实测：客户端收到 17203 后先发 7214 C_ChessFlyOrMove{mode}，玩家点棋子才发 7202。
        老实现把 7214 当成"选完棋子"直接 auto-move，等于抢走了玩家的操作。
        """
        loop = asyncio.get_event_loop()
        deadline = loop.time() + timeout
        while True:
            left = deadline - loop.time()
            if left <= 0:
                return None
            ev = await self.wait_event(
                {P_C_CHESS_MOVE, P_C_CHESS_FLY_OR_MOVE, P_C_CHESS_FLY}, timeout=left)
            if ev is None:
                return None
            _uid, kind, payload = ev
            if kind == P_C_CHESS_FLY_OR_MOVE:
                self.say("客户端选「走/飞」mode=%r，继续等棋子" % (payload,))
                continue
            gid = int(payload or 0)
            for g in p.alive_guns:
                if g.gun_id == gid:
                    self.say("客户端选棋子 gun=%d（协议 %d）" % (gid, kind))
                    return g
            self.say("协议 %d 的 gunId=%d 不是本玩家的棋子 → 继续等" % (kind, gid))

    async def play_turn(self, p, round_num):
        """一个玩家的回合：TurnStart → Move（掷骰/走子/战斗）→ End。"""
        self.turn_no += 1
        self.send_stage(STAGE_TURN_START, p, round_num, span=int(self.tick * 2))
        await asyncio.sleep(self.tick)
        self.send_stage(STAGE_MOVE, p, round_num, span=int(self.t_move()))
        moved = False
        if p.is_robot:
            await asyncio.sleep(self.tick)
            dice = self.roll_dice()
            self.broadcast(P_S_CHESS_ROLL_RESULT, enc_roll_result(p.uid, {p.order: dice}))
            self.say("AI 掷骰：player=%s dice=%d" % (p.uid, dice))
            await asyncio.sleep(self.tick)
            gun = self.ai_choose_gun(p, dice)
            if gun is None:
                self.say("AI 无棋子可用，跳过回合")
            else:
                _new, is_atk, tgt = self.resolve_move(p, gun, dice, 1)
                moved = True
                if is_atk:
                    await asyncio.sleep(self.tick)
                    self.resolve_battle(p, gun, tgt[1], tgt[0])
        else:
            # 真人：**掷骰是服务端驱动**（实测客户端从不发 7201；它收到 17203 后才发
            # 7214 C_ChessFlyOrMove{mode} 表示选「走/飞」，再由玩家点棋子发 7202）。
            await asyncio.sleep(max(self.tick, 2.0 * self.speed))
            dice = self.roll_dice()
            self.broadcast(P_S_CHESS_ROLL_RESULT, enc_roll_result(p.uid, {p.order: dice}))
            self.say("掷骰：player=%s dice=%d" % (p.uid, dice))
            gun = await self.wait_human_pick(p, self.t_move())
            if gun is None:
                # **不代走**（2026-10-14 返修实证）：服务端替真人棋子发 17206 会让客户端
                # DoChessMoveAnim 的 tween 回调 <DoChessMoveAnim>b__0 抛 NRE，约 250ms 后
                # UnityMain SIGSEGV（fault addr 0x74）→ 整个客户端进程死（实机复现 5 次，
                # 报告 logcat_chess_crash.txt:3289/4159）。不代走时客户端存活且能打到结算
                # （实机：GAME OVER 排名界面）。GF_CHESS_AUTO_MOVE=1 可恢复旧行为做对照。
                if os.environ.get("GF_CHESS_AUTO_MOVE") == "1":
                    gun = self.ai_choose_gun(p, dice)
                    self.say("玩家 %s 没选棋子（超时/无效）→ 自动走子（探针）" % p.uid)
                else:
                    self.say("玩家 %s 没选棋子（超时）→ 本回合不移动（不代走）" % p.uid)
            if gun is not None and not gun.placed:
                # 客户端首次为本方棋子发 7202/7206 ＝「上阵」（界面「已上阵 X/3」）：
                # 17204 的成员数据没有点位字段，客户端只凭 17206 才知道棋子在哪个点位，
                # 所以上阵要回一条 step=0、old=new=出发点的 17206。**只在客户端自己请求时
                # 才发**——服务端主动补发同样会触发上面的 NRE 崩溃（实测）。
                self.deploy_gun(p, gun)
                gun = None
            if gun is not None:
                _new, is_atk, tgt = self.resolve_move(p, gun, dice, 1)
                moved = True
                if is_atk:
                    self.resolve_battle(p, gun, tgt[1], tgt[0])
        if not moved:
            self.say("玩家 %s 本回合没有行动" % p.uid)
        self.send_stage(STAGE_END, p, round_num, span=int(self.t_end()))
        ev = await self.wait_event({P_C_CHESS_END}, timeout=self.t_end())
        if ev is None:
            self.say("玩家 %s 结束回合超时（继续）" % p.uid)
        return

    # ---------- 阶段机
    async def run_game(self):
        try:
            await self._run_game()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - 单房间异常不能拖垮网关
            self.say("对局异常：%r" % (e,))

    async def _run_game(self):
        self.started = True
        self.send_stage(STAGE_GAME_START_INIT, round_num=1, span=int(self.tick * 2))
        await asyncio.sleep(self.tick)
        self.send_stage(STAGE_SELECT_CAMP, round_num=1, span=int(self.t_camp()))
        # 实机：客户端要播「投骰决定选阵营顺序」的演出，再等玩家点地图/阵营
        await asyncio.sleep(max(self.tick, 8.0 * self.speed))
        ev = await self.wait_event({P_C_CHESS_SET_CAMP}, timeout=self.t_camp())
        if ev is not None:
            self.say("真人选阵营 camp=%d" % int(ev[2] or 0))
        else:
            self.say("选阵营超时（%ds）→ 服务端代选" % int(self.t_camp()))
        for p in self.players:
            # staticChipId 必须是 5139 里存在的 id：实测 0 → FlightChessCamp.SetChessChipData
            # → FlightChessChip..ctor(GetChipInfo(0)=null) NRE。阵营芯片取 20101..20401。
            self.broadcast(P_S_CHESS_SET_CAMP,
                           enc_set_camp(p.uid, p.order,
                                        camp_chip_map().get(p.order, 0),
                                        camp_chip_map().get(p.order, 0)))
        if os.environ.get("GF_CAMP_PROBE"):
            # 临时探针：逐个试 camp_id，客户端对无效 id 会打「不存在的camp_id：X」
            for probe in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 100, 101, 102, 103, 104,
                          201, 301, 302, 303, 304, 305, 1001, 1002, 10001, 10000001):
                self.broadcast(P_S_CHESS_SET_CAMP, enc_set_camp(self.players[0].uid, probe))
                await asyncio.sleep(0.3)
            self.broadcast(P_S_CHESS_SET_CAMP, enc_set_camp(self.players[0].uid,
                                                            self.players[0].order))
        await asyncio.sleep(self.tick)
        self.send_stage(STAGE_SELECT_TEAM, round_num=1, span=int(self.t_team()))
        for p in self.players:
            if p.is_robot:
                self.send_team(p)
            else:
                ev = await self.wait_event(
                    {P_C_CHESS_SET_TEAM, P_C_CHESS_PREPARE_SET_TEAM}, timeout=self.t_team())
                self.send_team(p)
                if ev is not None:
                    self.say("真人编队（协议 %d）teamId=%r" % (ev[1], ev[2]))
                else:
                    self.say("编队超时（%ds）→ 服务端用默认编队" % int(self.t_team()))
        for p in self.players:
            self.broadcast(P_S_CHESS_USER_STATUS,
                           enc_user_status(p.uid, is_ai=p.is_robot))
        await asyncio.sleep(self.tick)
        await self.place_all_on_board()
        for rnd in range(1, self.max_rounds + 1):
            self.send_stage(STAGE_ROUND_START, round_num=rnd, span=int(self.tick * 2))
            await asyncio.sleep(self.tick)
            for p in self.players:
                if p.surrendered:
                    continue
                await self.play_turn(p, rnd)
                if p.score >= self.goal_point:
                    self.winner = p
                    break
            if self.winner:
                break
        self.finish()

    def deploy_gun(self, p, gun):
        """「上阵」：把棋子摆到本方出发点（17206 step=0、old=new=出发点）。

        只在客户端自己发 7202/7206 选了这个棋子时调用（响应式，不主动补发）。
        参考：客户端 17206 分派 VA 0x34f5eac（Type 1=自己/2=敌方/5=跳伞）。
        """
        if gun.placed:
            return
        gun.placed = True
        gun.spot_id = p.departure
        mtype = 2 if p.is_robot else 1
        self.broadcast(P_S_CHESS_GUN_MOVE,
                       enc_gun_move(p.uid, mtype, gun.gun_id, p.departure, p.departure, 0, False))
        self.say("上阵：player=%s gun=%d 摆到出发点 %d" % (p.uid, gun.gun_id, p.departure))

    async def place_all_on_board(self):
        """开局把 4×8 个棋子“摆上棋盘”：每子一条 17206（出发点→出发点、stepNum=0）。

        **默认关闭**（GF_CHESS_DEPLOY=1 才开）：实机实测这套“服务端主动补发”会让客户端
        在 <DoChessMoveAnim>b__0 抛 NRE 后 SIGSEGV（2026-10-14，logcat 19:48:11 段），
        所以只保留为对照探针；正常路径走 deploy_gun()（客户端请求驱动）。
        """
        if os.environ.get("GF_CHESS_DEPLOY") != "1":
            return
        for p in self.players:
            for g in p.alive_guns:
                self.deploy_gun(p, g)
            await asyncio.sleep(0.15)

    def finish(self):
        """收尾：17201 S_ChessWin + 17221 S_GameStageEnd（同步，便于离线直测）。"""
        self.finished = True
        rank = {}
        order = sorted(self.players, key=lambda x: (-x.score, -len(x.alive_guns)))
        for i, p in enumerate(order):
            rank[p.uid] = i + 1
        if self.winner is None and order:
            self.winner = order[0]
        self.broadcast(P_S_CHESS_WIN, enc_win(rank, game_time=self.turn_no))
        self.broadcast(P_S_GAME_STAGE_END, enc_stage_end(STAGE_END))
        self.say("对局结束：winner=%s rank=%s" % (self.winner.uid if self.winner else "-", rank))
        # 任务进度（5189 chess「兵棋对局」）：账本在 L1 的 quest_progress，
        # 与 handlers._quest_tick 同一形状（day/week 两个周期 epoch + daily/
        # weekly 两个 {type: n} 桶）。同进程模式通过创建房间时绑定的回调结算，
        # 独立运行保持原本地记账，无需导入 handlers 或创建第二个服务实例。
        try:
            self.settle("chess")
        except Exception as e:  # noqa: BLE001
            log("任务进度 chess 记账失败：%r" % (e,))


# ---------------------------------------------------------------- 网关
class Gateway:
    def __init__(self, tick=1.0, turn_timeout=8.0, max_rounds=5, seed=None, speed=1.0,
                 bind_settlement=None, account_write=None):
        if 'state' not in globals():
            _bind_runtime()
        self.account_write = account_write
        self.bind_settlement = bind_settlement
        self.sessions = {}          # uid -> Session
        self.rooms = {}             # room_id -> ChessRoom
        self.next_room = 1001
        self.tick = tick
        self.turn_timeout = turn_timeout
        self.max_rounds = max_rounds
        self.seed = seed
        self.speed = speed

    def room_for_session(self, sess):
        """会话当前所在房间：优先用会话上记的 room_id（8010 会换新房）。"""
        rid = getattr(sess, "room_id", None)
        if rid is not None and rid in self.rooms and self.rooms[rid].generation == sess.generation:
            return self.rooms[rid]
        for room in self.rooms.values():
            if room.generation == sess.generation and sess.uid in room.sessions:
                sess.room_id = room.room_id
                return room
        return None

    @staticmethod
    def room_alive(room):
        """房间还能继续用吗：已结束、或阶段机 Task 已跑完 → 不能。

        实测坑（独立验收员）：房间被会话复用（room 1001），旧局跑完后 room.task 是
        已完成的 Task（不是 None），7213 的 `if room.task is None` 于是永不重启阶段机，
        客户端卡在阵营选择界面 0 秒不动 —— 只要网关不是刚重启的，第二局就永远开不起来。
        """
        if room is None:
            return False
        if room.finished:
            return False
        if room.task is not None and room.task.done():
            return False
        return True

    def create_room(self, sess, mission_id, user_num):
        """8010 建房 / 需要重开一局时：一律新建（旧房间留着不影响）。"""
        rid = self.next_room
        self.next_room += 1
        settle = self.bind_settlement(sess.generation, _quest_tick_local) if self.bind_settlement else None
        room = ChessRoom(rid, mission_id or 1, tick=self.tick,
                         turn_timeout=self.turn_timeout, max_rounds=self.max_rounds,
                         seed=self.seed, speed=self.speed, settle=settle)
        room.generation = sess.generation
        room.setup(sess.uid, human_name="", human_num=user_num)
        room.sessions[sess.uid] = sess
        self.rooms[rid] = room
        sess.room_id = rid
        return room

    def start_game(self, sess, mission_id):
        """8090/8200 → 建局（18090 由调用方回）；阶段机要等 7213 才启动。

        实机顺序：8200 → 18090 → 7230 → 17224 → 客户端 InitGame → 7213 → 17208。
        旧局已结束就重开一间新房（否则第二局永远卡在阵营选择）。
        """
        room = self.room_for_session(sess)
        if not self.room_alive(room):
            room = self.create_room(sess, mission_id or 1, 4)
        return room


class Session:
    """一条 socket 连接（大厅 + 对局共用同一条，实测日志：6001 → 8150 → 7230 同连接）。"""

    def __init__(self, writer, peer, gw, generation=None):
        self.generation = generation
        self.writer = writer
        self.peer = peer
        self.gw = gw
        self.uid = None
        self.session_key = None
        self.verified = False
        self.n = 0
        self.alive = True
        self.room_id = None      # 当前所在房间（8010/开局会换房）

    def send(self, pid, body=b""):
        log("S->C %s" % fmt_proto(pid, body))
        try:
            self.writer.write(encode_frame(pid, body))
        except Exception as e:  # noqa: BLE001
            self.alive = False
            log("   发送失败：%r" % (e,))

    async def handle(self, pid, body):
        self.n += 1
        log("C->S #%d %s" % (self.n, fmt_proto(pid, body)))
        if pid == P_C_VERIFY_SESSION:
            uid, key = dec_verify_session(body)
            self.uid = uid
            self.session_key = key
            self.verified = True
            self.gw.sessions[uid] = self
            log("   握手 → 回空 S_VerifySession")
            self.send(P_S_VERIFY_SESSION)
        elif pid == P_C_HEARTBEAT:
            self.send(P_S_HEARTBEAT)
        elif pid == P_C_RECONNECT:
            log("   重连请求（协议号 6029），先只记录")
        elif pid == P_C_LOBBY_CONNECT:
            # OnGetResponseLobbyConnected 不读字段 → 空体
            log("   大厅联机（8150）→ 回空 S_ChessLobbyConnect(18150)")
            self.send(P_S_LOBBY_CONNECT)
        elif pid == P_C_LOBBY_CREATE_ROOM:
            req = dec_create_room(body)
            room = self.gw.create_room(self, req["missionId"] or 1, req["userNum"] or 4)
            log("   建房：mission=%d userNum=%d → roomId=%d"
                % (req["missionId"], req["userNum"], room.room_id))
            self.send(P_S_LOBBY_CREATE_ROOM, enc_lobby_create_room(room.room_id))
        elif pid in (P_C_LOBBY_START_GAME, P_C_LOBBY_START_TUTORIAL):
            mid = dec_int_field(body, 1, 1) if pid == P_C_LOBBY_START_TUTORIAL else 1
            room = self.gw.start_game(self, mid or 1)
            log("   开局（%s）：mission=%d roomId=%d → 回 S_ChessLobbyStartGame{%d}"
                % (PROTO_NAMES.get(pid), room.mission_id, room.room_id, room.mission_id))
            self.send(P_S_LOBBY_START_GAME, enc_lobby_start_game(room.mission_id))
        elif pid == P_C_CHESS_CHECK_ROOM_READY:
            # 客户端 CoroutineWaitForServerReady：发 7230 → 等 17224（体可空）
            self.send(P_S_GAME_STAGE_ROOM_READY)
        elif pid == P_C_CHESS_INIT:
            room = self.gw.room_for_session(self)
            if not self.gw.room_alive(room):
                # 旧局已结束 → 重开一间新房（否则阶段机永不重启，客户端卡阵营选择）
                if room is not None:
                    log("   旧房间 %d 已结束（task.done=%s）→ 重开新房"
                        % (room.room_id, room.task.done() if room.task else "-"))
                room = self.gw.create_room(self, 1, 4)
            room.sessions[self.uid] = self
            log("   对局初始化（7213）→ 17208 + 每玩家 17204（room=%d）" % room.room_id)
            room.send_init_info()
            room.send_all_teams()
            if room.task is None or room.task.done():
                room.task = asyncio.ensure_future(room.run_game())
                log("   阶段机启动（room=%d）" % room.room_id)
        else:
            room = self.gw.room_for_session(self)
            if room is None:
                log("   未处理协议号 %d（只记录）" % pid)
                return
            payload = self._payload_for(pid, body)
            if pid in (P_C_CHESS_SET_TEAM, P_C_CHESS_PREPARE_SET_TEAM):
                # 客户端在「选择梯队」页点确定：选了真梯队发 7204，没选发 7236。
                # 实机：不立刻回 17204 的话这个模态一直盖在棋盘上不下去（验收截图实证）。
                p = room.player_of(self.uid)
                if p is not None:
                    log("   编队（%s teamId=%r）→ 回 17204 S_SetTeamInfo"
                        % (PROTO_NAMES.get(pid), payload))
                    room.send_team(p)
            room.client_event(self.uid, pid, payload)

    @staticmethod
    def _payload_for(pid, body):
        if pid == P_C_CHESS_MOVE:
            return dec_int_field(body, 1, 0)
        if pid == P_C_CHESS_FLY:
            return dec_int_field(body, 1, 0)
        if pid == P_C_CHESS_FLY_OR_MOVE:
            return dec_int_field(body, 1, 0)
        if pid == P_C_CHESS_SET_TEAM:
            return dec_int_field(body, 1, 0)
        if pid == P_C_CHESS_PREPARE_SET_TEAM:
            return dec_int_field(body, 1, 0)
        if pid == P_C_CHESS_SET_CAMP:
            return dec_int_field(body, 1, 0)
        if pid == P_C_CHESS_ATTACK:
            return dec_int_field(body, 2, 0)
        return None

    async def run(self, reader):
        try:
            while True:
                pid, body = await read_frame(reader)
                if self.gw.account_write is None:
                    await self.handle(pid, body)
                else:
                    with self.gw.account_write(self.generation):
                        await self.handle(pid, body)
                await self.writer.drain()
        except (asyncio.IncompleteReadError, ConnectionResetError):
            log("连接关闭 peer=%s (收 %d 帧)" % (self.peer, self.n))
        except Exception as e:  # noqa: BLE001 - 单连接异常不能拖垮服务
            log("连接异常 peer=%s: %r" % (self.peer, e))
        finally:
            self.alive = False
            try:
                self.writer.close()
            except Exception:  # noqa: BLE001
                pass


async def serve(host, port, gw, account_generation=None):
    async def on_conn(reader, writer):
        generation = account_generation() if account_generation else None
        if account_generation and generation is None:
            writer.close()
            return
        peer = writer.get_extra_info("peername")
        log("新连接 peer=%s" % (peer,))
        await Session(writer, peer, gw, generation=generation).run(reader)

    server = await asyncio.start_server(on_conn, host, port)
    addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
    log("chess_gateway 监听 %s（日志 %s）" % (addrs, LOG_FILE))
    async with server:
        await server.serve_forever()


# ---------------------------------------------------------------- 自测
def _uvarint(v):
    return pb_varint(v)


def _recv_frame(s):
    hdr = _readn(s, 4)
    (ln,) = struct.unpack("<I", hdr)
    payload = _readn(s, ln)
    (pid,) = struct.unpack("<h", payload[:2])
    return pid, payload[2:]


def _readn(s, n):
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise EOFError("连接提前关闭")
        buf += chunk
    return buf


def selftest_codec():
    """帧编解码 + 每条消息的编码/解析往返。"""
    checks = []

    def rt(name, pid, body, expect_fields):
        """走一遍帧封装/拆封 + 顶层字段解析；返回 (raw_body, dict)。"""
        frame = encode_frame(pid, body)
        (ln,) = struct.unpack("<I", frame[:4])
        assert ln == len(frame) - 4, "%s 长度字段 %d != %d" % (name, ln, len(frame) - 4)
        (got_pid, got_body) = struct.unpack("<h", frame[4:6])[0], frame[6:]
        assert got_pid == pid, "%s 协议号 %d != %d" % (name, got_pid, pid)
        assert got_body == body, "%s 体不一致" % name
        d = PBReader(got_body).dict()
        for fn, val in expect_fields.items():
            assert fn in d, "%s 缺字段 #%d（解出 %r）" % (name, fn, sorted(d))
            if val is not None:
                assert d[fn] == val, "%s 字段 #%d = %r != %r" % (name, fn, d[fn], val)
        checks.append(name)
        return got_body, d

    # 空体消息
    for pid in (P_S_VERIFY_SESSION, P_S_HEARTBEAT, P_S_LOBBY_CONNECT,
                P_S_GAME_STAGE_ROOM_READY):
        rt("空体 %s" % PROTO_NAMES[pid], pid, b"", {})
    # 大厅
    rt("S_ChessLobbyCreateRoom", P_S_LOBBY_CREATE_ROOM, enc_lobby_create_room(1001), {1: 1001})
    rt("S_ChessLobbyStartGame", P_S_LOBBY_START_GAME, enc_lobby_start_game(1), {1: 1})
    # C→S 解码
    assert dec_create_room(bytes([0x08, 1, 0x10, 4, 0x20, 1, 0x28, 1, 0x30, 1]))["userNum"] == 4
    checks.append("dec_create_room")
    uid, key = dec_verify_session(bytes([0x08]) + pb_varint(9900001) + bytes([0x12, 8]) + b"selftest")
    assert uid == 9900001 and key == "selftest", (uid, key)
    checks.append("dec_verify_session")
    assert dec_int_field(bytes([0x08, 7]), 1) == 7
    assert dec_int_field(bytes([0x08, 7]), 2) == 0
    assert dec_int_field(bytes([0x08, 1, 0x10, 2]), 2) == 2
    checks.append("dec_int_field")
    # S_ChessInitInfo / S_UserInfo（repeated 字段必须按出现次数数）
    users = [{"uid": 9900001, "name": "指挥官", "order": 1, "diceNum": 1, "isRobot": False},
             {"uid": 910000001, "name": "AI-1", "order": 2, "diceNum": 1, "isRobot": True}]
    raw, d = rt("S_ChessInitInfo", P_S_CHESS_INIT_INFO, enc_init_info(users, 1), {4: 1})
    subs = pb_repeated(raw, 1)
    assert len(subs) == 2, "userList 元素数 %d" % len(subs)
    first = PBReader(subs[0]).dict()
    assert first[1] == 9900001 and first[3] == 1, first
    assert first[2].decode("utf-8") == "指挥官", first
    assert first[4] == 1, "S_UserInfo.diceNum(#4) 必写：%r" % (first,)
    assert 5 not in first, "isRobot=false 不该写 #5：%r" % (first,)
    second = PBReader(subs[1]).dict()
    assert second[1] == 910000001 and second[5] == 1, second
    assert second[4] == 1, second
    checks.append("S_UserInfo")
    # S_SetTeamInfo + S_ChessGunInfo（17 个字段号）
    gun = Gun(9900001, 1, 1, 1, 113, 1)
    raw, d = rt("S_SetTeamInfo", P_S_SET_TEAM_INFO,
                enc_set_team_info(9900001, {1: gun.to_info()}), {1: 9900001})
    entries = pb_repeated(raw, 2)
    assert len(entries) == 1, entries
    entry = PBReader(entries[0]).dict()
    assert entry[1] == 1, entry
    gi = PBReader(entry[2]).dict()
    assert gi[7] == 9900001 and gi[9] == 100 and gi[11] == 100, gi
    assert gi[1] == 1 and gi[3] == 1 and gi[13] == 1 and gi[14] == 1, gi
    checks.append("S_ChessGunInfo")
    # GunImage（2026-10-14 根因）：必须是 5005 内 id 且非 0 —— 客户端拿它查
    # tBaseDatas<GunInfo>（无 0 键），查不到 → null → get_code 抛 NRE → 棋子全空。
    gi_ids = guninfo_ids()
    assert len(gi_ids) > 100 and 0 not in gi_ids, \
        "STC 5005 应是枪表且不含 id=0：%d 条" % len(gi_ids)
    assert gi[2] == 1 and gi[2] in gi_ids, "GunImage 必须是 5005 内 id：%r" % (gi,)
    img = sorted(gi_ids)[0]
    gun2 = Gun(9900001, 2, 1001, 1, 113, 1, gun_image=img)
    raw2, _d2 = rt("S_SetTeamInfo(gunImage≠gunId)", P_S_SET_TEAM_INFO,
                   enc_set_team_info(9900001, {2: gun2.to_info()}), {1: 9900001})
    gi2 = PBReader(PBReader(pb_repeated(raw2, 2)[0]).dict()[2]).dict()
    assert gi2[1] == 1001 and gi2[2] == img, "GunImage 可独立于 GunId：%r" % (gi2,)
    checks.append("S_ChessGunInfo.gunImage(5005)")
    # 阶段
    raw, d = rt("S_GameStage", P_S_GAME_STAGE, enc_game_stage(8, 100, 130, 0, 9900001, 2),
                {1: 8, 6: 2})
    assert d[5] == 9900001 and d[8] == b"", d
    checks.append("S_GameStage")
    # 掷骰
    raw, d = rt("S_ChessRollResult", P_S_CHESS_ROLL_RESULT,
                enc_roll_result(910000001, {0: 4}), {1: 910000001})
    assert len(pb_repeated(raw, 2)) == 1 and d[4] == b"", d
    assert PBReader(pb_repeated(raw, 2)[0]).dict() == {2: 4}, "map 键为 0 时不写（默认值）"
    raw2, _d2 = rt("S_ChessRollResult(非零键)", P_S_CHESS_ROLL_RESULT,
                   enc_roll_result(7, {2: 5}), {1: 7})
    assert PBReader(pb_repeated(raw2, 2)[0]).dict() == {1: 2, 2: 5}
    checks.append("S_ChessRollResult")
    # 移动
    raw, d = rt("S_ChessGunMove", P_S_CHESS_GUN_MOVE,
                enc_gun_move(910000001, 1, 3, 113, 119, 4, True),
                {3: 3, 4: 113, 5: 119, 6: 4, 7: 1})
    assert d[9] == b"", d
    checks.append("S_ChessGunMove")
    # 飞行
    raw, d = rt("S_ChessGunFly", P_S_CHESS_GUN_FLY, enc_gun_fly(7, 3, 116, -1),
                {1: 7, 2: 3, 3: 116})
    assert d[4] == 0xFFFFFFFFFFFFFFFF, "负数 direction 应写成 10 字节 varint：%r" % (d[4],)
    checks.append("S_ChessGunFly(负方向)")
    # 战斗
    raw, d = rt("S_ChessGunBattle", P_S_CHESS_GUN_BATTLE,
                enc_gun_battle(0, 3, 4, 0, 5, 2), {2: 3, 3: 4, 5: 5, 6: 2})
    raw, d = rt("S_ChessBattleRollResult", P_S_CHESS_BATTLE_ROLL_RESULT,
                enc_battle_roll_result(1, {0: 3}, 2, {0: 5}, 0, 3, 0, 5, {0: 3}, {0: 5}),
                {1: 1, 3: 2, 10: None})
    assert 16 in d and 11 not in d and 14 not in d, \
        "字段号 16 存在、且 11–14 不存在：%r" % (sorted(d),)
    raw2, d2 = rt("S_ChessBattleRollResult(orderList)", P_S_CHESS_BATTLE_ROLL_RESULT,
                  enc_battle_roll_result(1, {0: 3}, 2, {0: 5}, 0, 3, 0, 5, {0: 3}, {0: 5},
                                         orders=[{"orderType": 4}]), {1: 1})
    assert len(pb_repeated(raw2, 15)) == 1 and 16 in d2, sorted(d2)
    checks.append("S_ChessBattleRollResult(15/16)")
    raw, d = rt("S_ChessAttackHurt", P_S_CHESS_ATTACK_HURT,
                enc_attack_hurt(0, 20, 5, 80, 1000, False), {2: 5, 3: 80, 8: 20})
    assert d[8] == 20 and d.get(1, 0) == 0, "defHurt 字段号必须是 8：%r" % (d,)
    checks.append("S_ChessAttackHurt(defHurt=#8)")
    # 收尾
    raw, d = rt("S_ChessMoveEnd", P_S_CHESS_MOVE_END, enc_move_end(20101), {1: 20101})
    assert 2 not in d and d[3] == b"", "空 orderList 不写、changeList 写空子消息：%r" % (d,)
    raw, d = rt("S_ChessOrderList", P_S_CHESS_ORDER_LIST, enc_order_list(), {})
    assert 2 not in d and 3 in d and 1 not in d, "S_ChessOrderList 无 field 1：%r" % (sorted(d),)
    checks.append("S_ChessOrderList(field2/3)")
    raw, d = rt("S_GameStageEnd", P_S_GAME_STAGE_END, enc_stage_end(12), {1: 12})
    raw, d = rt("S_ChessWin", P_S_CHESS_WIN, enc_win({1: 1, 2: 2}, game_time=60), {5: 60})
    assert len(pb_repeated(raw, 1)) == 2, d
    checks.append("S_ChessWin")
    raw, d = rt("S_ChessUserStatus", P_S_CHESS_USER_STATUS, enc_user_status(7, is_ai=True),
                {1: 7, 2: 1})
    raw, d = rt("S_ChessSetCamp", P_S_CHESS_SET_CAMP, enc_set_camp(7, 2), {1: 7, 2: 2})
    raw, d = rt("S_ChessFlyEvent", P_S_CHESS_FLY_EVENT, enc_fly_event(7, 99), {1: 7, 2: 99})
    raw, d = rt("S_ChessEnemyMove", P_S_CHESS_ENEMY_MOVE, enc_enemy_move(1, 1, 10, 12, 2, 1),
                {1: 1, 3: 10, 4: 12, 5: 2})
    # S_ChessOrder（11 skillObject 可省）
    raw, d = rt("S_ChessOrder", P_S_GAME_STAGE,
                enc_game_stage(5, 1, 2, 0, 0, 1, orders=[{"orderType": 1, "targetId": 9}]), {1: 5})
    o = PBReader(pb_repeated(raw, 7)[0]).dict()
    assert o[2] == 1 and o[6] == 9 and 11 not in o, o
    checks.append("S_ChessOrder")
    return checks


def selftest_board():
    """棋盘模型：mission1 单环 52 点、52 步闭合、跳伞点可解析。"""
    _enter_offline_test_copy()
    b = ChessBoard(1)
    assert len(b.spots) == 52, "mission1 点位数 %d" % len(b.spots)
    assert len(b.ring) == 52, "环长 %d" % len(b.ring)
    assert b.next_sid(b.ring[-1], 1) == b.ring[0], "环没有闭合"
    steps = 0
    sid = b.ring[0]
    for _ in range(52):
        sid = b.next_sid(sid, 1)
        steps += 1
    assert sid == b.ring[0] and steps == 52, (sid, steps)
    back = b.next_sid(b.ring[0], -1)
    assert b.next_sid(back, 1) == b.ring[0], "正/负方向互逆失败"
    jumps = [s for s in b.spots.values() if s["jump"]]
    assert len(jumps) == 8, "跳伞点数量 %d" % len(jumps)
    for s in jumps:
        tgt, d = b.jump_of(s["sid"])
        assert tgt in b.spots, "跳伞目标 %d 不在点位表" % tgt
        assert d in (-1, 1), d
    dep = sorted(b.departures)
    assert dep == [1, 2, 3, 4], "Departure 的 player_order %r" % (dep,)
    # 走 steps 步
    end, done = b.advance(b.ring[0], 7, 1)
    assert done == 7 and end == b.ring[7], (end, done)
    return ["mission1: 52 点 / 52 步闭环 / 8 跳伞点 / 4 Departure"]


def _enter_offline_test_copy():
    from pathlib import Path
    expected = Path(BASE).parent
    tools = str(expected / 'tools')
    sys.path.insert(0, tools)
    try:
        from test_isolation import IsolationError, require_isolated_root
        from test_copy_runtime import enter_copy, require_copy_module
        root = require_isolated_root()
        if root != expected:
            raise IsolationError('chess selftest module is not from its guarded copy')
    finally:
        sys.path.remove(tools)
    if 'state' in globals():
        require_copy_module(root, 'state', state)
    enter_copy(root)
    if 'state' not in globals():
        _bind_runtime()
    return root


def selftest_rules():
    """规则层直测（不走 socket）：绕圈计分 / 战斗伤害与击毁 / 终局排名。

    这些是「服务端自定规则」（侦察未定：得点口径、伤害口径），直测只保证自洽不崩。
    """
    _enter_offline_test_copy()
    room = ChessRoom(9001, 1, tick=0, seed=7)
    room.setup(9900001, human_num=4)
    p, bot = room.players[0], room.players[1]
    assert len(p.guns) == room.member_num == 8, len(p.guns)
    assert p.departure == room.board.departure_of(1) and bot.departure == room.board.departure_of(2)
    assert all(g.spot_id == p.departure for g in p.guns), "起始都应在本方出发点"
    # 绕圈计分：把棋子放到出发点前一格，走 1 步回到出发点 → laps+1
    gun = p.guns[0]
    gun.spot_id = room.board.next_sid(p.departure, -1)
    assert gun.spot_id != p.departure
    new, is_atk, tgt = room.resolve_move(p, gun, 1, 1)
    assert new == p.departure and not is_atk and tgt is None, (new, is_atk, tgt)
    assert p.laps == 1 and p.score == 1, (p.laps, p.score)
    # 战斗：把敌人棋子摆在落点 → 17207/17205/17222 一轮
    target = bot.guns[0]
    target.spot_id = room.board.next_sid(p.departure, 1)
    hp0 = target.hp
    _n, is_atk, tgt = room.resolve_move(p, gun, 1, 1)
    assert is_atk and tgt is not None, (is_atk, tgt)
    hurt = room.resolve_battle(p, gun, tgt[1], tgt[0])
    assert hurt > 0 and target.hp == hp0 - hurt, (hurt, target.hp)
    target.hp = 1
    target.shield = 0
    room.resolve_battle(p, gun, bot, target)
    assert not target.alive and target.hp == 0, target.hp
    # 终局：先到 chess_goal_point 的人排名第 1
    p.score = room.goal_point
    global _SELFTEST_MODE
    prior = _SELFTEST_MODE
    _SELFTEST_MODE = True
    try:
        room.finish()
    finally:
        _SELFTEST_MODE = prior
    assert room.finished and room.winner is p, (room.finished, room.winner)
    # 房间生命周期回归（实机 bug：房间被复用 → 旧 task 不复跑 → 第二局永远开不起来）
    gw = Gateway(tick=0.005, max_rounds=1, seed=1)
    sess = _FakeSession(9900001)
    r1 = gw.start_game(sess, 1)
    assert gw.room_alive(r1), "新建的房间应是活的"
    assert gw.room_for_session(sess) is r1
    r1.finished = True
    assert not gw.room_alive(r1), "已结束的房间不能再复用"
    r2 = gw.start_game(sess, 1)
    assert r2 is not r1 and gw.room_alive(r2), "旧局结束后必须开新房"
    assert gw.room_for_session(sess) is r2, "会话必须切到新房"
    r2.task = _FakeTask()
    assert not gw.room_alive(r2), "阶段机 Task 已跑完也算结束"
    r3 = gw.start_game(sess, 1)
    assert r3 is not r2, "Task 跑完的旧房不能复用"
    return ["绕圈计分 / 战斗伤害与击毁 / 终局排名（goal_point=%d）/ 房间生命周期"
            % room.goal_point]


def selftest_team():
    """17204 编队数据链（2026-10-14「棋子不可见」修复的直测）。

    客户端三条硬约束：① GunImage 必须能在 STC 5005 里查到（PlayerChessData.
    get_gunInfo 的键；无 0 键）；② GunId 是 tBaseDatas 的全批去重键（GetID），
    4×8 个必须全局唯一；③ SkillChipId 必须在 5139 里（否则 FlightChessChip
    ..ctor(chipInfo=null) 抛 NRE）。
    """
    _enter_offline_test_copy()
    global player_gun_ids   # 只为「持枪表读不到」的兜底用例临时替换（用完还原）
    room = ChessRoom(9002, 1, tick=0, seed=3)
    room.setup(9900001, human_num=4)
    valid = guninfo_ids()
    assert len(valid) > 100, "读不到 STC 5005 枪表（%d 条）" % len(valid)
    assert 0 not in valid, "5005 不该有 id=0（有的话原 bug 就不成立了）"
    chips = chip_id_list()
    guns = [g for p in room.players for g in p.guns]
    assert len(guns) == 32, "4 人 × 8 棋子，实得 %d" % len(guns)
    all_ids = [g.gun_id for g in guns]
    assert len(set(all_ids)) == len(all_ids), \
        "GunId 全批必须唯一（客户端 tBaseDatas 去重键）：%r" % (sorted(all_ids),)
    for g in guns:
        assert g.gun_image in valid, \
            "GunImage %r 不在 5005 → 客户端 get_gunInfo 返回 null → 棋子建不出来" % (g.gun_image,)
        assert g.gun_image == g.gun_id, (g.gun_id, g.gun_image)
        assert 0 < g.gun_image, g.gun_image
        assert 1 <= g.gun_type <= 6, (g.gun_id, g.gun_type)
        assert gun_type_of_id(g.gun_id) == g.gun_type, (g.gun_id, g.gun_type)
        assert g.skill_chip_id in chips, "SkillChipId %r 不在 5139" % (g.skill_chip_id,)
    # 真人：编队 = 玩家实际持有的枪的前 8 把（升序）；不足才用 default_gun 补
    held = [x for x in player_gun_ids() if not valid or x in valid]
    human = room.players[0]
    assert len(human.guns) == room.member_num == 8, len(human.guns)
    assert [g.gun_id for g in human.guns] == held[:room.member_num], \
        "真人编队应取玩家持枪前 8 把：%r（持枪 %d 个）" \
        % ([g.gun_id for g in human.guns], len(held))
    for p in room.players[1:]:
        assert p.is_robot and len(p.guns) == 8, (p.uid, len(p.guns))
    # 兜底：l1.json 读不到（持枪为空）时真人退回 default_gun 分组，唯一性仍成立
    orig = player_gun_ids
    try:
        player_gun_ids = lambda: []
        room2 = ChessRoom(9003, 1, tick=0, seed=4)
        room2.setup(9900001, human_num=4)
        ids2 = [g.gun_id for p in room2.players for g in p.guns]
        assert len(ids2) == 32 and len(set(ids2)) == 32, \
            "无持枪数据时 GunId 仍需全批唯一：%r" % (sorted(ids2),)
        assert all(g.gun_image in valid for p in room2.players for g in p.guns)
        assert [g.gun_id for g in room2.players[0].guns] == room2._default_gun_ids()[:8], \
            "持枪表为空时真人应退回 default_gun 第 1 组：%r" \
            % ([g.gun_id for g in room2.players[0].guns],)
    finally:
        player_gun_ids = orig
    return ["17204 编队：真人持枪 %r / GunId 全批唯一 %d 个 / GunImage 全在 5005（%d 条）"
            % ([g.gun_id for g in human.guns], len(all_ids), len(valid))]


class _FakeSession:
    """只给 Gateway 用的最小会话壳（不碰 socket）。"""

    def __init__(self, uid):
        self.uid = uid
        self.room_id = None


class _FakeTask:
    def done(self):
        return True


def selftest_game(rounds=3, verbose=True):
    """副本离线整局：本地网关与模拟客户端（1 真人 + 3 机器人）。"""
    _enter_offline_test_copy()
    global _SELFTEST_MODE
    prior = _SELFTEST_MODE
    _SELFTEST_MODE = True
    try:
        return _play_offline_game(rounds, verbose)
    finally:
        _SELFTEST_MODE = prior


def _play_offline_game(rounds, verbose):
    _enter_offline_test_copy()
    if not _SELFTEST_MODE:
        raise RuntimeError('offline match must be run through selftest_game')
    import socket as _socket

    gw = Gateway(tick=0.005, turn_timeout=2.0, max_rounds=rounds, seed=20261013, speed=0.02)
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    started = {}

    async def _serve():
        stop = asyncio.Event()
        started["stop"] = stop
        sessions = set()

        def accepted(reader, writer):
            task = asyncio.create_task(Session(writer, writer.get_extra_info("peername"), gw).run(reader))
            sessions.add((task, writer))

        async with await asyncio.start_server(accepted, "127.0.0.1", 0) as listener:
            started["port"] = listener.sockets[0].getsockname()[1]
            ready.set()
            await stop.wait()
            listener.close()
            for task, writer in sessions:
                writer.close()
                task.cancel()
            await asyncio.gather(*(task for task, _ in sessions), return_exceptions=True)
            await asyncio.gather(*(writer.wait_closed() for _, writer in sessions), return_exceptions=True)

    def serve_thread():
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(_serve())
        except BaseException as exc:
            started["error"] = exc
        finally:
            ready.set()
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    th = threading.Thread(target=serve_thread, name="chess-selftest")
    th.start()
    try:
        ready.wait()
        if "error" in started:
            raise started["error"]
        with _socket.create_connection(("127.0.0.1", started["port"]), 3) as s:
            s.settimeout(15)
            return _selftest_play_game(s, gw, verbose)
    finally:
        try:
            if th.is_alive() and "stop" in started and not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(started["stop"].set)
                except RuntimeError:
                    if not loop.is_closed():
                        raise
        finally:
            th.join()
        if "error" in started:
            raise started["error"]


def _selftest_play_game(s, gw, verbose):
    _enter_offline_test_copy()
    if not _SELFTEST_MODE:
        raise RuntimeError('offline client must be run through selftest_game')
    human_uid = 9900001
    s.sendall(encode_frame(P_C_VERIFY_SESSION,
                           bytes([0x08]) + pb_varint(human_uid) + bytes([0x12, 8]) + b"selftest"))
    pid, _b = _recv_frame(s)
    assert pid == P_S_VERIFY_SESSION, "期望 16001，得到 %d" % pid
    s.sendall(encode_frame(P_C_LOBBY_CONNECT))
    pid, _b = _recv_frame(s)
    assert pid == P_S_LOBBY_CONNECT, "期望 18150，得到 %d" % pid
    # 推演开局：8200 {missionId:1} → 18090 {missionId:1}
    s.sendall(encode_frame(P_C_LOBBY_START_TUTORIAL, pb_int32(1, 1)))
    pid, body = _recv_frame(s)
    assert pid == P_S_LOBBY_START_GAME, "期望 18090，得到 %d" % pid
    assert PBReader(body).dict().get(1) == 1, "18090 missionId 不对：%r" % (body,)
    # 7230 → 17224
    s.sendall(encode_frame(P_C_CHESS_CHECK_ROOM_READY))
    pid, body = _recv_frame(s)
    assert pid == P_S_GAME_STAGE_ROOM_READY, "期望 17224，得到 %d" % pid
    assert body == b"", "17224 应为空体"
    # 7213 → 17208 + 17204×4
    s.sendall(encode_frame(P_C_CHESS_INIT))
    got_init = False
    teams = {}
    my_guns = []
    team_gun_ids = []
    gi_valid = guninfo_ids()
    while True:
        pid, body = _recv_frame(s)
        if pid == P_S_CHESS_INIT_INFO:
            got_init = True
            d = PBReader(body).dict()
            assert d.get(4) == 1, "17208 missionId=%r" % (d.get(4),)
            users = [PBReader(x).dict() for x in pb_repeated(body, 1)]
            assert len(users) == 4, "userList 长度 %d" % len(users)
            assert sum(1 for u in users if u.get(5) == 1) == 3, "isRobot 数量不对：%r" % (users,)
            assert any(u.get(1) == human_uid for u in users), "userList 里没有本机 uid"
            orders = sorted(u.get(3) for u in users)
            assert orders == [1, 2, 3, 4], "order 应为 1..4：%r" % (orders,)
            # S_UserInfo 必需字段：顺序给 17208 的四张玩家卡用（uid/name/order/diceNum）
            for u in users:
                assert u.get(1) and u.get(3) and u.get(4) == 1, "S_UserInfo 缺字段：%r" % (u,)
                assert u.get(2), "S_UserInfo.name 不能空：%r" % (u,)
        elif pid == P_S_SET_TEAM_INFO:
            d = PBReader(body).dict()
            uid = d.get(1)
            entries = pb_repeated(body, 2)
            guns = len(entries)
            for e in entries:
                entry = PBReader(e).dict()
                gi = PBReader(entry[2]).dict()
                assert gi.get(7) == uid, "gunList 里的 uid %r != %r" % (gi.get(7), uid)
                # 棋子可见性硬约束（2026-10-14 根因）：GunImage ∈ 5005 且全批唯一
                assert gi.get(2) in gi_valid, \
                    "GunImage %r 不在 STC 5005（客户端 get_gunInfo 返回 null）" % (gi.get(2),)
                assert 1 <= gi.get(3, 0) <= 6, "GunType 越界：%r" % (gi,)
                assert gi.get(5) in chip_id_list(), "SkillChipId 不在 5139：%r" % (gi,)
                team_gun_ids.append(gi.get(1))
                if uid == human_uid:
                    my_guns.append(entry[1])
            teams[uid] = guns
            if len(teams) == 3:
                # 7213 只先发机器人的队；真人的队要等它点「确定」才发（实机行为）
                s.sendall(encode_frame(P_C_CHESS_PREPARE_SET_TEAM, pb_int32(1, 1)))
            if len(teams) == 4:
                break
        elif pid == P_S_GAME_STAGE:
            pass                      # 阶段帧可能先到，等队列表收齐
        elif pid == P_S_CHESS_USER_STATUS:
            pass
        else:
            raise AssertionError("7213 后收到意外的 %s" % fmt_proto(pid, body))
    assert got_init, "没收到 17208"
    assert set(teams.values()) == {8}, "每人应 8 个人形，实得 %r" % (teams,)
    assert len(my_guns) == 8, "本机 gunList 槽位 %r" % (my_guns,)
    assert len(team_gun_ids) == 32 and len(set(team_gun_ids)) == 32, \
        "17204 全批 GunId 必须唯一（客户端 tBaseDatas 去重键）：%r" % (sorted(team_gun_ids),)
    # 主循环：跟随阶段机
    stages_seen = {}
    moves = 0
    win_rank = None
    deadline = time.time() + 90
    while time.time() < deadline:
        pid, body = _recv_frame(s)
        stages_seen[pid] = stages_seen.get(pid, 0) + 1
        if pid == P_S_GAME_STAGE:
            d = PBReader(body).dict()
            stage = d.get(1, 0)
            if stage == STAGE_SELECT_CAMP:
                s.sendall(encode_frame(P_C_CHESS_SET_CAMP, pb_int32(1, 1)))
            elif stage == STAGE_SELECT_TEAM:
                # 实机客户端点「确定」发的是 7236 CChessPrepareSetTeam（不是 7204）
                s.sendall(encode_frame(P_C_CHESS_PREPARE_SET_TEAM, pb_int32(1, 1)))
            elif stage == STAGE_END and d.get(5, 0) == human_uid:
                s.sendall(encode_frame(P_C_CHESS_END))
        elif pid == P_S_CHESS_ROLL_RESULT:
            d = PBReader(body).dict()
            if d.get(1) == human_uid:
                # 实机顺序：收到 17203 → 发 7214 选「走/飞」→ 再发 7202 选棋子
                s.sendall(encode_frame(P_C_CHESS_FLY_OR_MOVE, pb_int32(1, 2)))
                s.sendall(encode_frame(P_C_CHESS_MOVE, pb_int32(1, my_guns[0])))
        elif pid == P_S_CHESS_GUN_MOVE:
            moves += 1
        elif pid == P_S_CHESS_WIN:
            win_rank = {PBReader(e).dict()[1]: PBReader(e).dict()[2]
                        for e in pb_repeated(body, 1)}
        elif pid == P_S_GAME_STAGE_END:
            break
    else:
        raise AssertionError("整局超时（90s）")
    room = list(gw.rooms.values())[0]
    assert room.finished, "对局没有正常结束"
    assert room.winner is not None, "没有胜者"
    assert win_rank == {p.uid: i + 1 for i, p in enumerate(
        sorted(room.players, key=lambda x: (-x.score, -len(x.alive_guns))))}, win_rank
    assert stages_seen.get(P_S_CHESS_ATTACK_HURT, 0) == stages_seen.get(P_S_CHESS_GUN_BATTLE, 0), \
        "17207 与 17222 应一一对应：%r" % (stages_seen,)
    info = {
        "room": room.room_id, "winner": room.winner.uid, "rank": win_rank,
        "moves": moves, "stages": {PROTO_NAMES.get(k, k): v for k, v in stages_seen.items()},
        "team_gun_ids": sorted(team_gun_ids), "my_gun_ids": sorted(my_guns),
    }
    if verbose:
        print("---- 模拟局过程日志（尾部） ----")
        for ln in room.log_lines:
            print("   " + ln)
    return info


def selftest_live(addr):
    """连一个正在跑的网关走一遍握手（原行为，保留）。"""
    import socket as _socket
    host, _, port = addr.rpartition(":")
    s = _socket.create_connection((host, int(port)), 3)
    s.settimeout(3)
    body = bytes([0x08]) + _uvarint(9900001) + bytes([0x12, 8]) + b"selftest"
    s.sendall(encode_frame(P_C_VERIFY_SESSION, body))
    pid, rbody = _recv_frame(s)
    assert pid == P_S_VERIFY_SESSION, "期望 16001，得到 %d" % pid
    print("握手 OK: 收到 %d (%s) %dB" % (pid, PROTO_NAMES.get(pid), len(rbody)))
    s.sendall(encode_frame(P_C_HEARTBEAT))
    pid, rbody = _recv_frame(s)
    assert pid == P_S_HEARTBEAT, "期望 15999，得到 %d" % pid
    print("心跳 OK: 收到 %d (%s) %dB" % (pid, PROTO_NAMES.get(pid), len(rbody)))
    s.sendall(encode_frame(P_C_LOBBY_CONNECT))
    pid, rbody = _recv_frame(s)
    assert pid == P_S_LOBBY_CONNECT, "期望 18150，得到 %d" % pid
    print("大厅联机 OK: 收到 %d (%s) %dB" % (pid, PROTO_NAMES.get(pid), len(rbody)))
    s.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=19711)
    ap.add_argument("--tick", type=float, default=1.0, help="阶段间隔秒（实机用 1.0）")
    ap.add_argument("--turn-timeout", type=float, default=8.0)
    ap.add_argument("--speed", type=float, default=1.0,
                    help="等待时长缩放（<1 加速；实机 1.0 按 5146 表）")
    ap.add_argument("--max-rounds", type=int, default=5,
                    help="回合上限（到顶就按名次结算 17201/17221；验收要求一局 <10 分钟）")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--selftest", nargs="?", const="", metavar="HOST:PORT",
                      help="测试副本内离线自测（请勿传地址）")
    mode.add_argument("--live", metavar="HOST:PORT", help="连接指定网关，测试握手、心跳及大厅联机")
    args = ap.parse_args()
    if args.selftest:
        ap.error('--selftest 不接受地址；请显式使用 --live HOST:PORT 进行在线诊断')
    if args.live is not None:
        selftest_live(args.live)
        return
    if args.selftest is not None:
        root = _enter_offline_test_copy()
        # Keep deterministic held-first ownership inside the disposable copy.
        import tempfile
        from pathlib import Path
        global L1_FILE
        original = L1_FILE
        fixture = {"gun_with_user_info": [{"gun_id": str(i)} for i in range(16, 24)]}
        with tempfile.TemporaryDirectory(dir=root / '.tmp', prefix='chess_l1_') as work:
            path = Path(work) / 'l1.json'
            path.write_text(json.dumps(fixture), encoding='utf-8')
            L1_FILE = str(path)
            try:
                _run_offline_selftest()
            finally:
                L1_FILE = original
        return
    if __name__ == "__main__":
        sys.path.insert(0, BASE)  # also valid with Python -I
    _bind_runtime()
    log("启动 chess_gateway pid=%d py=%s tick=%s"
        % (os.getpid(), sys.version.split()[0], args.tick))
    gw = Gateway(tick=args.tick, turn_timeout=args.turn_timeout, max_rounds=args.max_rounds,
                 speed=args.speed)
    try:
        asyncio.run(serve(args.host, args.port, gw))
    except KeyboardInterrupt:
        log("停止（KeyboardInterrupt）")


def _run_offline_selftest():
    _enter_offline_test_copy()
    checks = selftest_codec()
    print("帧编解码自测通过：%d 项" % len(checks))
    for c in checks:
        print("   OK  %s" % c)
    for line in selftest_board():
        print("   棋盘 %s" % line)
    for line in selftest_rules():
        print("   规则 %s" % line)
    for line in selftest_team():
        print("   编队 %s" % line)
    info = selftest_game(rounds=3)
    print("模拟局通过：room=%d winner=%s moves=%d" % (info["room"], info["winner"], info["moves"]))
    print("   17204 真人槽位=%r" % (info["my_gun_ids"],))
    print("   17204 全批 GunId=%r（32 个唯一）" % (info["team_gun_ids"],))
    print("   收到 S 消息统计：%s" % info["stages"])


if __name__ == "__main__":
    main()
