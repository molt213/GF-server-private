"""handlers_impl 包 —— server/handlers.py 拆分后的汇聚点：import 全部实现模块
（@handler 靠 import 副作用注册路由）、把跨模块私有引用回填到使用方模块
命名空间（循环依赖统一在此收口，函数体零改动），并 re-export 公开符号与
handlers.py facade / tools/ 需要的私有符号。"""

from . import common, social, fairy, factory, train, sangvis, battle, battle_settle, target_train, defense, quest, shop, explore, index, activity, bingo_vote
from . import battle_field, breakout, event_routes, minigame_t2, roast_event, rogue_card, zlsr_event

# 公开符号 re-export（各实现模块的非下划线顶层名；同名均为同一对象）。
from .common import *  # noqa: F401,F403
from .social import *  # noqa: F401,F403
from .fairy import *  # noqa: F401,F403
from .factory import *  # noqa: F401,F403
from .train import *  # noqa: F401,F403
from .sangvis import *  # noqa: F401,F403
from .battle import *  # noqa: F401,F403
from .battle_settle import *  # noqa: F401,F403
from .target_train import *  # noqa: F401,F403
from .defense import *  # noqa: F401,F403
from .quest import *  # noqa: F401,F403
from .shop import *  # noqa: F401,F403
from .explore import *  # noqa: F401,F403
from .index import *  # noqa: F401,F403
from .activity import *  # noqa: F401,F403
from .bingo_vote import *  # noqa: F401,F403

# tools/ 与 facade 直接调用的私有符号（* 不带下划线名，这里显式 re-export）。
from .battle import _BATTLE, _BATTLE_STATE_PATH, _battle_spot_act, _spot_row_belong, _settle_spot_capture
from .social import _bc_period_now, _bc_hours, _bc_container_max, _bc_can_get, _bc_amount, _dorm_score_rows, _dorm_room_count
from .factory import _equip_strengthen_exp, _feed_gains, _EQUIP_RANK_FALLBACK, _gift_row_vals, _skill_train_plan
from .activity import _returnback_due
from .shop import _vehicle_component_lv_of, _develop_finished
from .common import _stc_rows, _save_mails
# v0.2.2 登录 settle 导出（含 state.repair_missing_item_ids 的 common 别名）
from .common import repair_missing_item_ids, settle_item_ids_now, settle_gun_favor_now
# v0.2.2 第二批登录/首页/商城 settle（月卡每日权益、前线协议 pt 镜像同步）
from .shop import settle_monthly_cards_now, settle_battlepass_pt_now
# v0.2.2 第三批登录 settle（改名卡补发 index；主线关预置 battle_settle）
from .index import settle_rename_card_now
from .index import settle_attendance_month_now
from .battle_settle import settle_main_missions_precreate_now
from .battle_settle import _mission_row
from .explore import _explore_adaptive
from .sangvis import _sangvis_level_of

# 跨模块私有引用回填：全部模块加载完后，把每个模块运行时引用到的其他实现
# 模块符号 setattr 进使用方命名空间（getattr 传同一对象，_BATTLE 等可变 dict
# 因此始终是同一个实例）。Attribute 赋值不产生顶层名，不会与定义重复。
_BACKFILL = (
    ("battle", "battle_settle", ("_attach_mission_result", "_mission_index",
        "_mission_row", "_refresh_type5_score",)),
    ("battle", "shop", ("_fairy_table_row",)),
    ("battle", "social", ("_friend_by_uid",)),
    ("battle_settle", "activity", ("_daily_grant_component",
        "_daily_grant_gun", "_daily_grant_prize", "_daily_info",
        "_daily_int", "_daily_sync_keys",)),
    ("battle_settle", "battle", ("BATTLE_AP_PER_TURN", "BATTLE_MOVE_COST",
        "NIGHT_VISION_BYPASS", "SUPPORT_LIMIT_STRICT", "_BATTLE",
        "_ally_instance_rows", "_ally_team_cfg",
        "_apply_random_event_wallet", "_attach_ally_spot_rows",
        "_attach_squad_sangvis_rows", "_auto_supply_on_supply_spots",
        "_battle_ap_max", "_battle_belong",
        "_battle_capture", "_battle_seed", "_battle_spot_act",
        "_build_ally_state", "_clear_battle_l1", "_enemy_instance_map",
        "_enemy_move_turn", "_enemy_spot_rows", "_fill_missing_spot_rows",
        "_is_support_ally_id",
        "_map_hostages", "_map_spot_extras", "_map_spot_routes",
        "_map_spots", "_mission_buildings", "_mission_special_type",
        "_mission_support_available", "_move_person_spot",
        "_night_capture_rows", "_night_enemy_rows", "_night_spots",
        "_night_spots_state",
        "_persist_battle", "_random_event_for_move", "_route_next_hop",
        "_save_battle_state", "_settle_spot_capture", "_settle_surround",
        "_split_support_spots", "_spot_act_rows", "_spot_hostage_fields",
        "_spot_if_random", "_spot_row_belong", "_static_ally_spots",
        "_summon_enemy_rows", "mission_other_skill_perform",)),
    ("battle_settle", "defense", ("SIMULATION_MISSION_MAX",
        "SIMULATION_MISSION_MIN", "_establish_param", "_item_number",
        "_simulation_grant",)),
    ("battle_settle", "explore", ("DAILY_MAIL_TTL", "DAILY_MAIL_TYPE",
        "_furniture_ids_of", "_settle_mail_path",)),
    ("battle_settle", "fairy", ("_fairy_lv_by_exp",)),
    ("battle_settle", "social", ("_friend_by_uid", "_friend_fairy_groups",
        "_friend_team_gun_rows", "_friend_team_sangvis_rows",
        "_friends_load", "_player_gun_pool",)),
    ("battle_settle", "train", ("_table_meta", "gun_fix_guns",)),
    ("common", "explore", ("_chess_grant_gift", "_furniture_ids_of",)),
    ("common", "factory", ("GUN_COLLECT_KEY", "_gun_5005",
        "_gun_collect_ids",)),
    ("common", "fairy", ("FAIRY_LV_MAX", "_new_fairy_row",)),
    ("common", "shop", ("prize_rows",)),
    ("common", "social", ("_refresh_dorm_meta",)),
    ("common", "train", ("IMPULSE_ITEM", "IMPULSE_MAX", "IMPULSE_PERIOD",
        "_new_equip_row",)),
    ("defense", "battle", ("RANDOM_EVENT_RES_KEYS",
        "_apply_random_event_wallet", "_map_spots", "_random_event_for_spot",
        "_route_ids", "_spot_if_random",)),
    ("defense", "battle_settle", ("_mission_user_row",)),
    ("defense", "explore", ("_scale_package",)),
    ("defense", "sangvis", ("SANGVIS_BP_CAP",)),
    ("explore", "defense", ("_establish_param",
        "settle_simulation_daily_now",)),
    ("factory", "activity", ("_empty_package",)),
    ("factory", "battle_settle", ("_gun_level_by_exp",)),
    ("factory", "index", ("_sync_outhouse_build", "roll_gun",)),
    ("factory", "sangvis", ("_sangvis_skill_max",)),
    ("factory", "shop", ("_collect_gate", "_fairy_table_row",
        "_formula_input_level",)),
    ("factory", "social", ("ITEM_SKIN_EXCHANGE", "_furniture_rows",
        "_refresh_dorm_meta", "_self_friend_uid", "_sync_blackcard_mirror",
        "_vehicle_ally_template", "_vehicle_row", "_vehicle_skill_id",
        "_vehicle_unlocked_nodes",)),
    ("factory", "train", ("_equip_5038_row", "_equip_roll_spec",
        "_new_equip_row",)),
    ("fairy", "factory", ("EQUIP_CALIBRATION_ITEM", "QUICK_DEVELOP_ITEM",
        "_apply_fairy_skill_act", "_contract_payable", "_fairy_skill_group",
        "_fairy_skill_max", "_game_config_float", "_multi_slots",
        "_pay_quick_item", "_pay_quick_train", "_pay_wallet",
        "_skill_train_plan_group", "_upgrade_acts", "_wallet_payable",)),
    ("fairy", "index", ("_cost_quad", "_sync_outhouse_build", "_wheel",)),
    ("fairy", "shop", ("_collect_gate", "_develop_duration",
        "_develop_quick_ok", "_equip_acts", "_formula_of", "_obtain_flags",)),
    ("index", "activity", ("sangvis_gasha",)),
    ("index", "common", ("_gun_collect_add", "_new_gun_row", "_stc_rows",)),
    ("index", "defense", ("_establish_param", "_item_number",
        "_recovery_due", "_settle_energy", "_settle_ssoc", "_ssoc_interval",
        "settle_simulation_daily_now", "settle_simulation_missions_now",)),
    ("index", "explore", ("_chess_grant_gift", "_explore_info",
        "_pet_furniture_ids", "_settle_mail_path",)),
    ("index", "factory", ("QUICK_DEVELOP_ITEM", "_contract_payable",
        "_favor_add", "_multi_costs", "_pay_quick_item", "_vehicle_fix_rows",
        "_vehicle_full_life", "_vehicle_row_by_instance", "_wallet_payable",
        "settle_gun_collect_now", "settle_gun_upgrade_now",)),
    ("index", "quest", ("_career_grades", "_daily_block", "_daily_state_get",
        "_quest_claim_ids", "_quest_complete_count", "_quest_done_ids",
        "_quest_ledger_load", "_quest_ledger_prune", "_quest_ledger_save",
        "_quest_progress_view", "_quest_row_package", "_rows_of",
        "_weekly_accum_apply_claim", "_weekly_accum_item_num",
        "_weekly_accum_value",
        "_weekly_block", "_weekly_row", "adjutant_set",
        "settle_datacell_now",)),
    ("index", "sangvis", ("_gun_id_list", "settle_sangvis_bp_now",)),
    ("index", "shop", ("_act_rows_of", "_bp_pt_view", "_develop_duration",
        "_develop_ident", "_develop_quick_ok", "_equip_acts",
        "_formula_5068_gun_ids", "_formula_input_level", "_formula_of",
        "_obtain_flags", "_org_bounty_claimed", "_pending_key",
        "ensure_battlepass_row_now", "settle_monthly_cards_now",
        "settle_battlepass_pt_now",)),
    ("index", "social", ("_bc_collectible", "_dorm_current_room", "_gun_row",
        "_refresh_dorm_meta", "_self_friend_uid",
        "settle_blackcard_mirror_now",)),
    ("index", "train", ("FIX_LIFE_FULL", "_equip_5038_row", "_equip_result",
        "_fix_rows", "_squad_fix_rows", "_squad_row", "gun_fix_guns",
        "settle_squad_skill_now", "start_equip_develop",)),
    ("quest", "battle", ("_BATTLE",)),
    ("quest", "battle_settle", ("_mission_row",)),
    ("sangvis", "defense", ("_simulation_response",)),
    ("sangvis", "factory", ("UPGRADE_ACT_KEY", "_apply_sangvis_skill_act",
        "_pay_quick_train", "_upgrade_acts",)),
    ("sangvis", "index", ("gun_preset_to_team",)),
    ("sangvis", "train", ("FIX_LIFE_FULL", "QUICK_FIX_ITEM",
        "_SANGVIS_CHIP_FALLBACK", "_fix_rows", "_free_fix_slot",)),
    ("shop", "activity", ("SANGVIS_REWARD_TO_TYPE", "_colon_pairs",
        "_empty_package", "_gasha_ts", "_new_sangvis_row",
        "_sangvis_id_values", "_sangvis_type_row_for", "sangvis_reward_map",)),
    ("shop", "defense", ("_establish_table",)),
    ("shop", "explore", ("_chess_grant_gift", "_scale_package",)),
    ("shop", "factory", ("QUICK_DEVELOP_ITEM", "_game_config_float",
        "_game_config_floats", "_stc_5005_row",)),
    ("shop", "fairy", ("_FAIRY_TABLE_FALLBACK",)),
    ("shop", "index", ("_report_quick_cost",)),
    ("shop", "quest", ("_rows_of",)),
    ("shop", "sangvis", ("_sangvis_in_team", "_sangvis_row", "_sangvis_star",)),
    ("shop", "social", ("_ensure_bc", "_ensure_room_decoration",
        "_refresh_dorm_meta",)),
    ("shop", "train", ("_new_equip_row",)),
    ("social", "defense", ("_establish_table",)),
    ("social", "factory", ("_favor_add", "_gift_consume", "_gift_favor",
        "_gift_poster_furniture", "_gift_skin",)),
    ("social", "quest", ("_datacell_cfg", "_datacell_clock",)),
    ("train", "activity", ("_new_component_row",)),
    ("train", "battle_settle", ("_add_free_exp", "_free_exp_amount",
        "_gun_level_by_exp",)),
    ("train", "defense", ("_item_number",)),
    ("train", "factory", ("EQUIP_ADJUST_RAW_MAX", "QUICK_DEVELOP_ITEM",
        "_apply_gun_skill_act", "_contract_payable", "_favor_add",
        "_gift_consume", "_gift_row_vals", "_multi_costs", "_multi_slots",
        "_pay_quick_item", "_pay_quick_train", "_skill_train_plan",
        "_upgrade_acts", "_wallet_payable",)),
    ("train", "fairy", ("_fairy_lv_by_exp",)),
    ("train", "index", ("EQUIP_STAR_TIERS", "_cost_quad", "_preset_uid",
        "_sync_outhouse_build", "_tier_weights", "_wheel",
        "equip_produce_develop",)),
    ("train", "sangvis", ("SANGVIS_MAX_EXP_DEFAULT", "_sangvis_level_of",)),
    ("train", "shop", ("_chip_add_exp", "_chip_cfg_map", "_chip_color",
        "_chip_payload", "_chip_rows", "_collect_gate", "_develop_duration",
        "_develop_quick_ok", "_equip_acts", "_formula_5068_equip_pool",
        "_formula_input_level", "_formula_of", "_obtain_flags",)),
)

for _dst, _src, _names in _BACKFILL:
    _src_mod = globals()[_src]
    _dst_mod = globals()[_dst]
    for _n in _names:
        setattr(_dst_mod, _n, getattr(_src_mod, _n))

# 全量符号注入：把各实现模块的全部顶层名（含下划线私有名）灌进本包命名
# 空间。回归门/tools 直接 `import handlers` 后按属性取私有符号（如
# handlers._multi_slots），单文件时代它们就住在 handlers 模块 dict 里；
# 拆包后由这里统一承接（同名都是同一对象）。
for _m in (common, social, fairy, factory, train, sangvis, battle,
           battle_settle, target_train, defense, quest, shop, explore, index, activity, bingo_vote):
    globals().update({k: v for k, v in vars(_m).items()
                      if not k.startswith("__")})
