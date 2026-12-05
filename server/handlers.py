"""M3 业务接口处理器。

gfserver 把 `/index.php/<wid>/<Ctl>/<Act>` 的 "Ctl/Act" 路由到这里；每个 handler
接收 (uid, req)，返回要回给客户端的对象（gfserver 负责封 AC.AuthCode 信封）。

数据源（都在服务端目录内，改文件即改游戏）：
  content/player/l1.json   玩家数据（mtime 热加载）
  data/stc/<name>.json     静态表（51 张命名表，mtime 热加载）

schema 来源（M3 侦察定案）：
  - 真实响应样本：`server/samples/samples.json`（从 gfport 抓包解密，见
    tools/decrypt_samples.py）；dormInfo / Sangvis/gasha / Battlepass/index /
    Mall/staticTables / Index/home 的结构都取自样本。
  - 无样本的端点先用 L1 同名块 + 最小合法结构，按客户端 crashLog 迭代补齐。

本文件现在只是 facade：正文按域拆在 handlers_impl/ 包里（common/social/fairy/
factory/train/sangvis/battle/battle_settle/defense/quest/shop/explore/index/
activity），@handler 注册靠 import 副作用发生；跨模块私有引用的循环依赖在
handlers_impl/__init__.py 里统一回填收口。
"""
from handlers_impl import *  # noqa: F401,F403

# tools/ 里被直接调用的私有名（import * 不带下划线名，显式 re-export）。
from handlers_impl import (
    _BATTLE, _BATTLE_STATE_PATH,
    _bc_period_now, _bc_hours, _bc_container_max, _bc_can_get, _bc_amount,
    _equip_strengthen_exp, _develop_finished, _feed_gains, _returnback_due,
    _EQUIP_RANK_FALLBACK, _vehicle_component_lv_of, _stc_rows, _mission_row,
    _gift_row_vals, _explore_adaptive, _dorm_score_rows, _dorm_room_count,
    _battle_spot_act, _spot_row_belong, _skill_train_plan,
    _settle_spot_capture, _save_mails, _sangvis_level_of,
)

# 回归门/tools 按属性直接取包内全部符号（含下划线私有名）：__init__ 已把各
# 实现模块的顶层名全量注入包命名空间，这里整体摊进 handlers 模块，与单文件
# 时代「符号都住在 handlers 模块 dict」的形态保持一致。
import handlers_impl as _handlers_impl_pkg

globals().update({k: v for k, v in vars(_handlers_impl_pkg).items()
                  if not k.startswith("__")})
del _handlers_impl_pkg
