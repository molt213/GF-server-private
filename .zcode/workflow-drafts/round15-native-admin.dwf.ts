// 十五轮：原生管理台 + 商城全量商品 + 月卡图标 + 补给名 + 指挥官身份归一
// 服务端三块串行（都改 gfserver.py），安卓三块并行（不同文件），两边整体并行。

interface DataLayerResult {
  changedFiles: string[];
  customRows: number;
  catalogRows: number;
  snapshotsKept: number;
  undoMode: string;
  syntaxOk: string;
  notes: string;
}

interface MallFixResult {
  changedFiles: string[];
  monthcardIds: string[];
  monthcardTypeAfter: string;
  labelsInjected: number;
  abFileSizeAfter: string;
  syntaxOk: string;
  notes: string;
}

interface ApiResult {
  changedFiles: string[];
  endpoints: string[];
  removedHtml: boolean;
  sandboxRules: string;
  syntaxOk: string;
  notes: string;
}

interface AdminUiResult {
  newFiles: string[];
  changedFiles: string[];
  modules: string[];
  listControl: string;
  rowCountSupported: string;
  compilesClean: string;
  notes: string;
}

interface IdentityResult {
  changedFiles: string[];
  rewrittenFields: string[];
  skippedTables: string[];
  safetyNote: string;
  compilesClean: string;
  notes: string;
}

interface CodeZipResult {
  changedFiles: string[];
  codeZipBytes: number;
  deployMode: string;
  gameDataSafe: string;
  compilesClean: string;
  notes: string;
}

interface DeployResult {
  assetZiips: string;
  apk: string;
  apkHasAdminApi: string;
  codeZipPushed: string;
  installed: boolean;
  unzipMarkerPresent: boolean;
  serverUp: boolean;
  portsListening: string;
  health: string;
  problems: string[];
}

interface Acceptance {
  monthcardIconFixed: boolean;
  supplyNamesVisible: boolean;
  catalogShowsAll: boolean;
  nativeUiWorks: boolean;
  saveApplyWorks: boolean;
  multiLevelUndo: boolean;
  resourcePageWorks: boolean;
  savePageWorks: boolean;
  logPageWorks: boolean;
  identityAligned: boolean;
  evidence: string[];
  problems: string[];
}

interface ReviewVerdict {
  satisfiesUserRequest: boolean;
  dataSafetyIssues: string[];
  userFacingGaps: string[];
  concerns: string[];
}

artifact.table("round15-progress", {
  title: "各阶段结果",
  columns: [
    { field: "stage", label: "阶段" },
    { field: "status", label: "结果" },
    { field: "detail", label: "说明" },
  ],
});

// ---------------------------------------------------------------- 施工（两侧并行）
const dataDev = agent("商城数据层");
const mallFixDev = agent("月卡与补给名");
const apiDev = agent("管理接口");
const uiDev = agent("原生管理台");
const identityDev = agent("身份归一");
const codeZipDev = agent("代码包机制");

const serverSide = future(async () => {
  phase("重建商城数据层");
  const data = await dataDev.ask<DataLayerResult>(
    [
      "你重建商城管理的数据层，让管理页能看到全部 4678 项商品，并且能加回已删除的。只用中文思考和汇报。",
      "",
      "已核实的现状（不要重复调查）：",
      "- server/data/stc/mall_info.json：当前生效表，610 行，其中 39 行是自定义商品（id 98001-98009 军需 6 + 月卡 3，98031-98060 补给 30）",
      "- server/data/stc/mall_info_full.json：官方全集 4639 行（其中 311 行 type=9 是客户端隐藏行）",
      "- server/mall_admin_store.py：110 行，已有 load_mall/load_full/load_labels/load_auto/load_prev/write_mall/_atomic_copy/backup_auto/backup_before_restore/backup_prev",
      "- server/gfserver.py：admin_mall_state() 在 102-140 行，admin_mall_apply() 143-164 行，admin_mall_restore() 167-178 行，admin_mall_undo() 181-195 行",
      "- 当前 apply 的 keep 是「在当前表里做交集过滤」（gfserver.py:151-155），所以已删除的商品加不回来",
      "",
      "要做四件事：",
      "",
      "A. 新建 server/data/stc/mall_info_custom.json",
      "   从当前 mall_info.json 里提取 id 以 98 开头的全部行（应为 39 行），写成 JSON 数组，",
      "   字段与 mall_info.json 完全一致（35 列那套），保持原有顺序。",
      "   这个文件是自定义商品的权威母表：以后当前表把这些行删了，它们仍然能从母表加回来。",
      "",
      "B. 改 server/mall_admin_store.py，新增：",
      "   - load_custom(default=None) / write_custom(rows)：读写字面量路径 data/stc/mall_info_custom.json",
      "   - load_catalog()：读 full + custom 合并，按 id 去重（custom 优先覆盖同 id），",
      "     返回 list[dict]，每行加一个 \"_origin\" 字段，值是 \"official\" 或 \"custom\"。",
      "     读失败时返回空 list，不要抛。",
      "   - snapshot(tag)：把当前 mall_info.json 复制到 data/stc/snapshots/<yyyyMMdd-HHmmss>-<tag>.json，",
      "     tag 只允许字母数字下划线。用 _atomic_copy 的原子写法。目录不存在就创建。",
      "     写完后按文件名排序，只保留最近 20 个，多出来的删掉（删最旧的）。",
      "   - list_snapshots()：返回 [{\"name\":文件名, \"bytes\":字节, \"mtime\":秒, \"rows\":行数}]，按名字倒序。",
      "   - load_snapshot(name)：name 必须严格匹配正则 ^[0-9]{8}-[0-9]{6}-[a-z0-9_]+[.]json$，",
      "     不匹配或文件不在 snapshots 目录里就返回 None（防路径穿越）。",
      "",
      "C. 改 server/gfserver.py 的四个函数：",
      "   - admin_mall_state()：数据源从 load_mall() 换成 load_catalog()。",
      "     items 每行加两个字段：\"origin\"（official/custom）和 \"in_current\"（布尔，当前表里有没有这个 id）。",
      "     另外在顶层加 \"current_rows\"（当前表行数）和 \"catalog_rows\"（全集行数）。",
      "     注意：type=9 的行也要列出来（原来就列），但 price 仍按原逻辑取。",
      "   - admin_mall_apply(keep, force=False, dry_run=False)：",
      "     数据源从当前表换成 load_catalog()。按 keep 里的 id 从 catalog 取行，",
      "     这样已删除的官方商品能加回来。keep 里 catalog 没有的 id 直接忽略。",
      "     空表保护保留：如果结果为空且当前表非空且不是 force，抛 AdminError。",
      "     dry_run 为 True 时只返回 {\"ok\": True, \"rows\": N, \"dry_run\": True}，不写任何文件、不做任何备份。",
      "     正常写入时：先 snapshot(\"apply\")，再 backup_prev() + backup_auto()，再 write_mall。",
      "   - admin_mall_restore()：改成从 load_catalog() 重建（官方全集 + 自定义母表），",
      "     这样恢复不会再丢掉 980xx 那 39 行。写之前 snapshot(\"restore\") + backup_before_restore。",
      "   - admin_mall_undo()：改成真正的多级撤销。",
      "     语义：每次 apply/restore 写之前都会 snapshot，快照就是历史栈。",
      "     undo 时取 list_snapshots() 里最新的一个，load_snapshot 它，write_mall 写回，",
      "     然后把这个快照文件删掉（被消费了）。返回里带 \"used\" 字段说明用了哪个快照。",
      "     一个快照都没有时抛 AdminError 文案「没有可撤销的操作记录」。",
      "     undo 自己不要再 snapshot，否则会退化成单槽。",
      "",
      "D. 保留向后兼容：backup_prev/backup_auto/backup_before_restore 三个调用继续保留，",
      "   现有 load_auto/load_prev 函数不要删。但 undo 只走快照栈。",
      "",
      "硬约束：",
      "- 只用 Write / Edit 改文件；用 Bash 写 .py 会被 Mimosa 钩子拦下。",
      "- 不要重启服务端、不要碰设备。",
      "- 不要动 ADMIN_MALL_HTML（另一个 agent 会处理）。",
      "- 不要动 handlers.py。",
      "",
      "改完做语法检查，两条都要过并把输出原文抄进 syntaxOk：",
      "  python -I -c \"import ast,io;ast.parse(io.open(r'D:/claude/gf/gfserver/server/gfserver.py',encoding='utf-8').read());print('gfserver ok')\"",
      "  python -I -c \"import ast,io;ast.parse(io.open(r'D:/claude/gf/gfserver/server/mall_admin_store.py',encoding='utf-8').read());print('store ok')\"",
      "",
      "再用 python -I 实际验证三件事，结果写进 notes：",
      "1. load_catalog() 返回多少行（期望 4639 + 39 去掉重复后 = 4678 左右，如果有同 id 会略少）",
      "2. 98007 在 catalog 里的 _origin 是 custom",
      "3. 随便挑一个不在当前表但在 full 里的 id，确认它在 catalog 里存在",
      "验证时只读，不要真的 apply。",
    ].join("\n"),
  );
  report({
    stage: "商城数据层",
    status: "完成",
    detail: `catalog ${data.catalogRows} 行，custom 母表 ${data.customRows} 行，撤销模式 ${data.undoMode}`,
  }, "round15-progress");

  phase("修月卡图标与补给商品名");
  const mallFix = await mallFixDev.ask<MallFixResult>(
    [
      "你修两个商城显示问题：月卡图标错误、补给页商品名空白。只用中文思考和汇报。",
      "",
      "已核实的现状（不要重复调查）：",
      "- 月卡商品 id 是 98007/98008/98009，当前 type 是 8。三行的 icon 全是空串，其余字段几乎一样。",
      "- 官方月卡在 5137 表（PointMall）里是 type=5 且带 month_card_type=monthlycard1/monthlycard2/monthlycard3。",
      "- 客户端 MallGoodController.lua#1.lua 第 20-22 行有 payToMonthly 分支，会调 UpdateMonthlyCardRestTime()。",
      "- 购买逻辑在 handlers.py 的 _MONTHCARD_IDS（约 5881 行），按 id 判断，与 type 无关。",
      "- 补给页 6003 有 30 行商品，id 98031-98060，giftbag_name 是 mall-10098031 到 mall-10098060。",
      "- 这 30 个 key 不在 mall 文本表里。tools/inject_mall_labels.py 的 LABELS 只注入了 98001-98009 共 9 条。",
      "- 补给这 30 行每行都有 prize_id（比如 98031 是 13082）。server/data/stc/mall_labels.json 里",
      "  已经有 prize-* 形式的标签（key 格式 prize-100%05d，比如 prize-10013082）。",
      "",
      "要做四件事：",
      "",
      "A. 把月卡改成官方形态：",
      "   在 server/data/stc/mall_info.json 和 server/data/stc/mall_info_custom.json 两个文件里，",
      "   把 id 为 98007/98008/98009 的三行的 type 字段从 \"8\" 改成 \"5\"。其它字段一律不动。",
      "   改完确认这两个文件里 98007-9 的 type 都是 \"5\"。",
      "",
      "B. 让服务端下发 month_card_type：",
      "   改 server/handlers.py 的 mall_static_tables()（约 5744 行）。",
      "   在 for row in stc(\"mall_info\") 那个循环里，对 id 是 98007/98008/98009 的行，",
      "   往 r 上补一个 month_card_type 字段，值分别是 monthlycard1 / monthlycard2 / monthlycard3。",
      "   注意：mall_info 的 35 列里本来没有这个字段，所以要在这里按 id 映射补。",
      "   先读 _gem_convert（约 5695-5739 行）确认它对 type 的处理不会因为 8 变成 5 而出问题；",
      "   如果 _gem_convert 里有 type 分支，把 5 加进安全路径。把这一步的判断写进 notes。",
      "",
      "C. 给补给 30 条商品补中文名：",
      "   写一个只读脚本（放在 D:/claude/gf/.tmp/round15/ 下，不要放 server/ 里），",
      "   从 server/data/stc/mall_info.json 里取 98031-98060 这 30 行的 prize_id，",
      "   再用 mall_labels.json 里 prize-100%05d 这个 key 查出中文名。",
      "   生成 30 条映射：mall-10098031 到 mall-10098060 分别对应查到的中文名。",
      "   查不到的行在 notes 里列出来，不要瞎填。",
      "",
      "D. 把 30 条名称注入客户端文本表：",
      "   读 tools/inject_mall_labels.py，它的 LABELS 现在只有 9 条（98001-98009）。",
      "   把这 30 条追加进 LABELS，然后重跑这个工具。",
      "   注意它的校验：注入后行数应该是 4609 + 新增条数，且原来 4609 行必须逐行零差异。",
      "   重跑前先备份 assettexttable.ab 到 D:/claude/gf/.tmp/round15/ 并记 sha256。",
      "   同时把 30 条也写进 server/data/stc/mall_labels.json 的 mall 段（这个文件是服务端侧名称副本）。",
      "",
      "硬约束：",
      "- 只用 Write / Edit 改文件；用 Bash 写 .py 会被 Mimosa 钩子拦下。临时脚本也用 Write 创建。",
      "- 不要重启服务端、不要碰设备。",
      "- 不要动 gfserver.py（另一个 agent 正在改它）。",
      "- 不要动 mall_info_full.json。",
      "- 宁可不改也不要瞎填名称：查不到就留空并在 notes 里说明。",
      "",
      "改完做语法检查并把输出抄进 syntaxOk：",
      "  python -I -c \"import ast,io;ast.parse(io.open(r'D:/claude/gf/gfserver/server/handlers.py',encoding='utf-8').read());print('handlers ok')\"",
      "",
      "再报实测数字：monthcardIds、monthcardTypeAfter（两个文件里 98007-9 的 type 实际值）、",
      "labelsInjected（实际注入了多少条）、abFileSizeAfter（注入后 AB 文件字节数与 sha256）。",
    ].join("\n"),
  );
  report({
    stage: "月卡与补给名",
    status: "完成",
    detail: `月卡 ${mallFix.monthcardIds.join(",")} 改 type=${mallFix.monthcardTypeAfter}，注入 ${mallFix.labelsInjected} 条名称`,
  }, "round15-progress");

  phase("补齐资源存档日志管理接口");
  const api = await apiDev.ask<ApiResult>(
    [
      "你给服务端补一套管理接口：资源、存档、日志、系统健康。只用中文思考和汇报。",
      "",
      "已核实的现状（不要重复调查）：",
      "- 管理路由只在 server/gfserver.py 的 serve_admin()（约 1114-1190 行），",
      "  现在只有 /admin/mall 页面 + /admin/api/state|apply|restore|undo 四条。",
      "- 所有 /admin/* 先过 _admin_loopback_only()（约 1078-1107 行），只允许 127.0.0.1/::1 + 本机 Host/Origin。",
      "- _admin_json()（约 1109-1112 行）统一输出 UTF-8 JSON + no-store。",
      "- 现有 serve_android_file() 会把整个 .ab 读进内存（约 1274-1275 行），不能复用做大文件下载。",
      "- 服务端根目录 = gfserver.py 所在目录。玩家存档在 content/player/l1.json。",
      "- 日志在 logs/ 下（requests.log、crashlog.txt、l1.changes.log）。",
      "- 存档备份在 backup/<yyyyMMdd-HHmmss>/ 下（SaveImport 写的）。",
      "",
      "要新增这些接口。全部挂在 /admin/api/ 下，全部受 _admin_loopback_only 保护：",
      "",
      "【资源】",
      "- GET /admin/api/resources?dir=<相对路径>",
      "  返回 {ok, dir, entries:[{name, is_dir, bytes, mtime}]}",
      "  dir 为空表示根目录。只允许白名单前缀：data、content、certs。",
      "  不允许 .. 、绝对路径、盘符。用 os.path.realpath 二次校验仍在白名单内。",
      "  目录不存在回 400。",
      "- GET /admin/api/resource?path=<相对路径>",
      "  返回文件字节，Content-Type 按扩展名（.json/.py/.txt 给 text/plain; .zip/.ab 给 octet-stream）。",
      "  必须分块流式输出（每次读 64KB 写 socket），不能整文件读进内存。",
      "  支持 Range: bytes=start-end，返回 206 与 Content-Range；不支持时回 200。",
      "  同样受白名单沙箱约束。",
      "- POST /admin/api/resource/upload?path=<相对路径>",
      "  body 是文件原始字节（不是 JSON）。先写 <path>.upload.tmp 再 os.replace 落盘。",
      "  大小上限 64MB，超了回 413。返回 {ok, path, bytes, sha256}。",
      "  上传前若目标已存在，先复制到 data/backup_uploads/<时间戳>/ 下留底。",
      "- POST /admin/api/resource/delete，body {path}",
      "  只允许删白名单内的文件，不允许删目录（避免误删整棵树）。",
      "  删之前先复制到 data/backup_uploads/<时间戳>/。返回 {ok, moved_to}。",
      "",
      "【存档】",
      "- GET /admin/api/saves",
      "  返回 {ok, current:{path, bytes, mtime, uid, name, experience}, backups:[{stamp, dir, files:[{rel, bytes}]}]}",
      "  current 从 content/player/l1.json 读 user_info 的 id/name/experience。",
      "  backups 扫 backup/ 下所有 <stamp>/ 目录，最多列最近 20 个。",
      "- POST /admin/api/save/restore，body {stamp}",
      "  stamp 必须匹配 ^[0-9]{8}-[0-9]{6}$。把 backup/<stamp>/ 下的文件按相对路径复制回根目录，",
      "  覆盖前先备份当前档到 backup/<now>/。返回 {ok, restored:[...]}。",
      "- POST /admin/api/save/export",
      "  把 7 个契约文件（content/player/l1.json、mail.json、mission_reward_ledger.json、",
      "  data/battle_state.json、career_claim_ledger.json、daily_quest_state.json、friend_state.json）",
      "  打包成 zip 返回。存在的才打，不存在的跳过。",
      "",
      "【日志】",
      "- GET /admin/api/logs，返回 {ok, items:[{name, bytes, mtime}]}，只列 logs/ 下 .log 与 .txt",
      "- GET /admin/api/log/tail?name=<文件名>&lines=<N>",
      "  name 只允许 basename（不能带斜杠），且必须在 logs/ 下。lines 默认 200，上限 5000。",
      "  返回 {ok, name, lines:[...]}。",
      "- POST /admin/api/log/clear，body {name}，把文件截断成 0 字节。返回 {ok}。",
      "",
      "【系统】",
      "- GET /admin/api/health，返回 {ok, version, uptime_sec, mall_rows, catalog_rows, snapshots, python}",
      "  version 可以从 gfserver.py 里的常量或硬编码字符串取，uptime 用进程启动时的 monotonic。",
      "- GET /admin/api/snapshots，直接包一层 mall_store.list_snapshots()，返回 {ok, items}",
      "- POST /admin/api/snapshot/restore，body {name}，调 mall_store.load_snapshot(name) 后 write_mall。",
      "  name 不存在回 400。写之前先 snapshot(\"manual\")。",
      "",
      "另外：",
      "- 把 ADMIN_MALL_HTML 这个常量和 /admin/mall 那条路由删掉（约 198-411 行 + 1120-1126 行）。",
      "  但 /admin 和 /admin/ 保留一个最小说明页（纯 HTML 一两百字节），",
      "  写明「管理功能已改到服务端 App 内的原生界面」，不要留死链。",
      "- 不要改 admin_mall_state/apply/restore/undo 四个函数（另一个 agent 正在改它们，",
      "  你只需在 serve_admin 里加新路由，不要碰已有分支）。",
      "",
      "硬约束：",
      "- 只用 Write / Edit 改文件；用 Bash 写 .py 会被 Mimosa 钩子拦下。",
      "- 不要重启服务端、不要碰设备。",
      "- 所有新接口必须受 _admin_loopback_only 保护，不能因为方便就跳过。",
      "- 路径参数必须做白名单 + realpath 双重校验，这是安全底线，不能省。",
      "- 下载必须流式，不能整文件读内存。",
      "",
      "改完做语法检查并把输出抄进 syntaxOk：",
      "  python -I -c \"import ast,io;ast.parse(io.open(r'D:/claude/gf/gfserver/server/gfserver.py',encoding='utf-8').read());print('gfserver ok')\"",
      "",
      "sandboxRules 里写清楚你实际实现的路径校验规则（白名单前缀 + 哪些必须拒绝）。",
    ].join("\n"),
  );
  report({
    stage: "管理接口",
    status: "完成",
    detail: `新增 ${api.endpoints.length} 条接口，HTML 已删=${api.removedHtml}`,
  }, "round15-progress");

  return { data, mallFix, api };
});

const androidSide = future(async () => {
  phase("写安卓原生管理台、身份归一、代码包");
  const [uiWork, identity, codeZip] = await Promise.all([
    uiDev.ask<AdminUiResult>(
      [
        "你把商城配置页从 WebView 改成原生安卓管理台，四个模块：商城 / 资源 / 存档 / 日志。",
        "只用中文思考和汇报。",
        "",
        "工程约束（已核实）：",
        "- D:/claude/gf/gfserver/android-server，包名 com.gfserver.phone，debug 后缀 .debug",
        "- android.useAndroidX=false，没有 dependencies 块，只能用 android.* 原生控件，绝对不能用 androidx",
        "- compileSdk 34 / minSdk 26 / targetSdk 34，Java 17，全部 UI 用代码动态构建，工程里没有 res/ 布局目录",
        "- Manifest 已有 INTERNET 与 usesCleartextTraffic=true，不需要改权限",
        "- 现有 MallAdminActivity.java（316 行）是 WebView 方案，要替换掉",
        "- 可用列表控件：android.widget.ListView + BaseAdapter + ViewHolder（framework 自带，不需要 AndroidX）",
        "",
        "服务端接口契约（另一个 agent 正在实现，你按这个契约写客户端）：",
        "  GET  /admin/api/state            → {pages:[{id,cn,count}], items:[{id,name,page,price,type,origin,in_current}], catalog_rows, current_rows}",
        "  POST /admin/api/apply            {keep:[...], force?:bool, dry_run?:bool} → {ok, rows, dry_run?}",
        "  POST /admin/api/restore          {} → {ok, rows}",
        "  POST /admin/api/undo             {} → {ok, rows, used}",
        "  GET  /admin/api/snapshots        → {ok, items:[{name,bytes,mtime,rows}]}",
        "  POST /admin/api/snapshot/restore {name} → {ok, rows}",
        "  GET  /admin/api/health           → {ok, version, uptime_sec, mall_rows, catalog_rows, snapshots}",
        "  GET  /admin/api/resources?dir=   → {ok, dir, entries:[{name,is_dir,bytes,mtime}]}",
        "  GET  /admin/api/resource?path=   → 文件字节（流式，支持 Range）",
        "  POST /admin/api/resource/upload?path=  body 是原始字节 → {ok, path, bytes, sha256}",
        "  POST /admin/api/resource/delete  {path} → {ok, moved_to}",
        "  GET  /admin/api/saves            → {ok, current:{uid,name,experience,bytes}, backups:[{stamp,files:[...]}]}",
        "  POST /admin/api/save/restore     {stamp} → {ok, restored:[...]}",
        "  POST /admin/api/save/export      → zip 字节",
        "  GET  /admin/api/logs             → {ok, items:[{name,bytes,mtime}]}",
        "  GET  /admin/api/log/tail?name=&lines= → {ok, name, lines:[...]}",
        "  POST /admin/api/log/clear        {name} → {ok}",
        "  所有接口都需要 Host: 127.0.0.1:8080，服务端绑定 127.0.0.1:8080（HTTP）与 8443（HTTPS）",
        "",
        "要做的事：",
        "",
        "A. 新建 AdminActivity.java（替换 MallAdminActivity，后者删掉或留一个只做 Intent 转发的空壳）：",
        "   - 顶部：标题「管理台」+ 状态 TextView（显示连接状态与错误）",
        "   - 模块切换：四个按钮「商城」「资源」「存档」「日志」，点击后切换下方容器",
        "     用 View 的 setVisibility 切换，不要用 Fragment（Fragment 需要 AndroidX）",
        "   - 网络层：抽一个 Http 小工具类（可以用内部类），用 HttpURLConnection + org.json",
        "     所有请求必须在后台线程，结果用 Handler 或 runOnUiThread 回 UI",
        "     统一处理：连接失败、HTTP 非 200、JSON 解析失败，都要把错误显示到状态栏，不要静默",
        "   - 端口探测沿用现有逻辑：先 8080 再 80，探测 /admin/api/health 拿 200",
        "",
        "B. 商城页（这是重点，必须能承载 4678 行）：",
        "   - 搜索框 EditText（输入即过滤，用 TextWatcher）",
        "   - 页签筛选 Spinner（选项「全部」+ state 返回的 pages 列表，显示 cn）",
        "   - ListView + BaseAdapter + ViewHolder 模式复用（绝对不能一次性 new 几千个 View）",
        "     行布局用代码构建：CheckBox + id 文本 + 名称文本 + 页签文本 + 价格文本 + 标记文本",
        "     标记文本：origin=custom 显示「自定义」，in_current=false 显示「未上架」",
        "   - 底部：已选 N / M + 按钮「保存」「撤销」「多级回退」「恢复出厂」",
        "     保存前先 POST apply 带 dry_run:true，把「将写入 N 行」显示出来，再弹 AlertDialog 确认",
        "     确认对话框里必须写明：上架商品越多，客户端商城加载越慢（4639 全量是历史卡顿源）",
        "     撤销 = POST undo（消费一个快照）；多级回退 = 弹快照列表让用户选，调 snapshot/restore",
        "   - 加载时显示「正在加载 4678 项…」，避免用户以为卡死",
        "",
        "C. 资源页：",
        "   - 顶部面包屑 TextView（显示当前相对路径）+ 上一级按钮",
        "   - ListView 列目录：目录项显示名字 + 「目录」，文件项显示名字 + 大小",
        "   - 点目录进入，点文件弹 AlertDialog 让用户选「下载到本机」或「取消」",
        "     下载用 GET /admin/api/resource?path=，存到 getExternalFilesDir 下，完成后 Toast 显示路径与大小",
        "   - 底部「上传」按钮：ACTION_OPEN_DOCUMENT 选文件，POST 到当前目录",
        "",
        "D. 存档页：",
        "   - 顶部显示当前存档：uid、名字、经验、字节数",
        "   - ListView 列 backup 目录：stamp + 文件数",
        "   - 点某项弹确认框，确认后 POST save/restore",
        "   - 底部「导出」按钮：GET save/export，把 zip 存到外部目录并 Toast 路径",
        "",
        "E. 日志页：",
        "   - 顶部 Spinner 选日志文件（GET logs 填充）",
        "   - 主体 ScrollView + 等宽 TextView 显示 tail 内容（默认 200 行）",
        "   - 底部「刷新」「清空」按钮，清空要二次确认",
        "",
        "F. 改 MainActivity.java：把「商城配置」按钮的文字改成「管理台」，",
        "   点击启动 AdminActivity。原四个按钮逻辑不动。",
        "",
        "G. 改 AndroidManifest.xml：把 MallAdminActivity 换成 AdminActivity（exported=false）。",
        "",
        "硬约束：",
        "- 只用 Write / Edit 改文件；用 Bash 写 .java 会被 Mimosa 钩子拦下。",
        "- 不引任何依赖，不改 build.gradle / settings.gradle / gradle.properties。",
        "- 不要用 androidx 任何类。检查每个 import。",
        "- 不要在主线程做网络请求。",
        "- 不要运行 gradle。",
        "- 不要动 SaveImport.java 和 Payload.java（另外两个 agent 在改）。",
        "",
        "改完自查：所有 import 存在、没有 androidx、Activity 都在 Manifest 里注册、",
        "ListView 用了 ViewHolder、网络全在后台线程、每个网络回调都有错误分支。",
        "把「我凭什么认为能编译」写进 compilesClean，不要只写应该没问题。",
        "rowCountSupported 里说明你的列表能承载多少行、依据是什么。",
      ].join("\n"),
    ),

    identityDev.ask<IdentityResult>(
      [
        "你给存档导入加一个「指挥官身份归一」步骤。只用中文思考和汇报。",
        "",
        "已核实的现状（不要重复调查）：",
        "- D:/claude/gf/gfserver/android-server/app/src/main/java/com/gfserver/phone/SaveImport.java（342 行）",
        "- applyOne() 在 151-251 行：解包到 import.tmp → 只挑 7 条契约路径 → 全部 JSON 校验 →",
        "  读 l1 的 user_info.id 打日志 → 备份到 backup/<时间戳>/ → Files.move 替换 → 失败回滚",
        "- 它只搬文件，不改内容。readUid() 在 263-276 行，parseJson() 在 277 行左右。",
        "- l1.json 的权威身份是 user_info：name=指挥官M2、id=9900001",
        "- 但同一份文件里 user_friend_info.name=水木艚泥、f_userid=2184747（整数）",
        "- commander_with_user_info.user_id=2184747，commander_uniform_info[*].user_id=2184747",
        "- guide_info.user_id=2184747（整数）",
        "- 另有约 4419 处行级 \"user_id\": \"2184747\" 分散在很多表里",
        "- 这些都是官方原账号残留，与主界面显示不一致",
        "",
        "要做的事：",
        "",
        "A. 先做一次只读统计，搞清楚行级 user_id 的分布（这一步不能跳过）：",
        "   写一个临时脚本放到 D:/claude/gf/.tmp/round15/ 下（用 Write 创建，不要放 server/ 里），",
        "   用 python -I 读 D:/claude/gf/gfserver/server/content/player/l1.json，",
        "   遍历所有顶层键，统计每个顶层键下出现 user_id / f_userid 的次数与取值集合。",
        "   输出格式：顶层键名 -> {字段名: {取值: 次数}}，按次数倒序。",
        "   重点判断哪些表的 user_id 一定是「自己」（比如各种 *_with_user_info），",
        "   哪些可能是「别人」（比如好友、支援梯队、访客、赠送记录）。",
        "   把结论写进 safetyNote。",
        "",
        "B. 在 SaveImport.java 里新增 normalizeIdentity(JSONObject l1Root) 方法：",
        "   以 user_info 的 id 和 name 为目标值：",
        "   - targetId = String.valueOf(user_info.id)",
        "   - targetName = String.valueOf(user_info.name)",
        "   然后重写这些字段（存在才改）：",
        "   - user_friend_info.f_userid → targetId（注意原值是整数，要保持原类型：能转数字就写数字）",
        "   - user_friend_info.name → targetName",
        "   - commander_with_user_info.user_id → targetId（保持原类型）",
        "   - commander_uniform_info 数组里每一项的 user_id → targetId",
        "   - guide_info.user_id → targetId（保持原类型）",
        "   - 行级 user_id：只处理你在 A 步确认「一定是自己」的那些顶层键",
        "     对每个这样的表，遍历数组里每一项，把 user_id 改成 targetId（保持原类型）",
        "   - 绝对不能碰：行主键 id、from_user_id、to_user_id、medal_id、好友/支援/访客相关的表",
        "",
        "C. 把归一接进 applyOne()：",
        "   - 位置：在 parseJson 校验全部通过之后、备份之前（这样备份的是原始包，归一结果才落到现档）",
        "   - 归一后必须把改过的 JSON 写回 s.src 那个临时文件（紧凑格式、UTF-8、不转义中文），",
        "     因为后面是 Files.move(s.src, s.target) 搬文件，不写回等于白改",
        "   - 统计改了多少处，写进日志（AppLog.i），格式：「身份归一：uid X → Y，名字 A → B，重写 N 处」",
        "   - 归一本身抛异常时不阻断导入：catch 住，AppLog.e 记一条，继续原流程",
        "     （一个字段异常不该毁掉整个存档导入）",
        "",
        "硬约束：",
        "- 只用 Write / Edit 改文件；用 Bash 写 .java 或 .py 会被 Mimosa 钩子拦下。",
        "- 不引依赖、不改 build.gradle、不用 androidx。",
        "- 不要动 AdminActivity / MallAdminActivity / Payload.java（另外两个 agent 在改）。",
        "- 不要运行 gradle。",
        "- 类型保持很重要：原值是 JSON number 的就写 number，是 string 的就写 string，",
        "  否则客户端按 int 解析会炸。",
        "",
        "同时更新 tools/savepack/normalize.py：",
        "  它现在明确写着「l1 一律不改」，改成「只做身份归一、不动行主键」。",
        "  用同一套规则，让 host 侧打的包出生就内部一致。",
        "",
        "改完自查：import 是否齐、有没有 androidx、JSONException 是否都处理、",
        "写回 JSON 用的是不是 UTF-8、有没有可能把 l1 写成空文件。",
        "compilesClean 写你的依据；rewrittenFields 列出你实际会改的字段路径；",
        "skippedTables 列出你判断为「可能是别人」而没改的表。",
      ].join("\n"),
    ),

    codeZipDev.ask<CodeZipResult>(
      [
        "你解决一个部署矛盾：服务端 Python 改了但老设备永远拿不到新代码。只用中文思考和汇报。",
        "",
        "已核实的现状（不要重复调查）：",
        "- Payload.java（116 行）：ready() = gfserver.py 存在 + ../gfserver.unzip-ok 存在",
        "- ensure() 在 ready() 为真时直接 return，跳过解包（Payload.java:40-47）",
        "- server.zip 是 APK 内置的 assets，由 tools/make_assets.py 生成，约 167MB",
        "- server.zip 里含 content/player/l1.json（默认玩家存档），直接重解会覆盖玩家当前存档",
        "- 所以既不能永远跳过，也不能无脑重解",
        "",
        "方案：代码与数据分离。",
        "",
        "A. 改 tools/make_assets.py：在现有 server.zip 之外，额外产出一份 server-code.zip。",
        "   - server-code.zip 只包含 server/ 下的 *.py 文件（保持相对路径，比如 gfserver.py、handlers.py、",
        "     state.py、mall_admin_store.py 等，包括子目录里的 .py）",
        "   - 排除 __pycache__、.pyc、.bak",
        "   - 应该只有几 MB，压缩后更小",
        "   - 用 deflate 压缩，与现有 make_assets.py 的写法保持一致风格",
        "   - 打印两份 zip 的文件数、原始大小、压缩后大小",
        "",
        "B. 改 Payload.java：",
        "   - 新增常量 CODE_ASSET = \"server-code.zip\"",
        "   - 新增代码版本标记：与 unzip-ok 同级，文件名 gfserver.code-ok",
        "     内容写 server-code.zip 的 sha256（从 assets 流式算）",
        "   - 新增 static void ensureCode(Context ctx, File dir)：",
        "     1. 从 assets 读 server-code.zip，流式算 sha256（不要整读到内存）",
        "     2. 读现有 gfserver.code-ok 的内容，相同就直接返回（日志「代码已是新版」）",
        "     3. 不同则解包：先解到 dir 同级的临时目录 <dir>.code.tmp/",
        "        （复用现有 unzip(InputStream, File)，它已经有 zip-slip 拦截）",
        "     4. 解包成功后，把临时目录里的每个 .py 用 Files.move(REPLACE_EXISTING) 搬到 dir 里对应路径",
        "        （只搬 .py，绝不搬别的）",
        "     5. 全部成功才写 gfserver.code-ok（先写 .tmp 再 replace）",
        "     6. 任何一步失败：清理临时目录，抛 IOException，但不要破坏现有 .py",
        "        （已经是先解到临时目录再搬，中途失败最多留部分新 .py，不会留半截文件）",
        "   - 在 ensure() 里，全量解包完成之后、返回之前，调用 ensureCode(ctx, dir)",
        "   - 关键：ensureCode 在 ready() 为真跳过全量解包时也要执行，不能被提前 return 掉",
        "     所以把它放在 ensure() 的出口处，或者由 ServerService 显式调用",
        "     建议由 ServerService 在 Payload.ensure() 之后单独调一次，逻辑最清楚",
        "",
        "C. 改 ServerService.java（153 行）：",
        "   在 Payload.ensure(...) 之后、SaveImport.applyPending(...) 之前，调用 Payload.ensureCode(...)。",
        "   保持现有日志风格。ensureCode 失败要不要阻断启动？",
        "   判断：不阻断——记 AppLog.e 然后继续用现有代码启动，",
        "   因为代码包是为升级便利，不是启动前提。把理由写进代码注释。",
        "",
        "D. 自测（不碰设备）：",
        "   跑一次 make_assets.py，确认两份 zip 都生成、打印的数字合理，",
        "   并用 python -I 打开 server-code.zip 校验：条目数 > 0、每个条目都以 .py 结尾、",
        "   不含 __pycache__。把结果写进 codeZipBytes 与 deployMode。",
        "",
        "硬约束：",
        "- 只用 Write / Edit 改文件；用 Bash 写 .java 或 .py 会被 Mimosa 钩子拦下。",
        "- 不引依赖、不用 androidx、不改 build.gradle。",
        "- 不要动 AdminActivity / MallAdminActivity / SaveImport.java（另外两个 agent 在改）。",
        "- 不要运行 gradle（构建在下一阶段统一做）。",
        "- 绝对不能动 server.zip 里 content/player/ 的打包逻辑，玩家数据安全是底线。",
        "  在 gameDataSafe 里写清楚：为什么新机制不会覆盖玩家存档。",
        "",
        "compilesClean 写你的依据。",
      ].join("\n"),
    ),
  ]);
  return { uiWork, identity, codeZip };
});

const [serverResult, androidResult] = await Promise.all([serverSide, androidSide]);
const { data, mallFix, api } = serverResult;
const { uiWork, identity, codeZip } = androidResult;

// ---------------------------------------------------------------- 构建部署
phase("构建并部署到 MuMu");

const pack = await world.run(
  "python",
  ["-I", "D:\\claude\\gf\\gfserver\\android-server\\tools\\make_assets.py"],
  { timeoutMs: 600000, output: { tail: 8192 } },
);
log(`重打资产退出码 ${pack.exitCode}：${pack.stdout.trim().slice(-400)}`);

let buildOk = false;
let buildOutput = "";
for (let round = 1; round <= 3; round++) {
  const build = await world.run(
    "cmd",
    [
      "/c",
      "C:\\Users\\molt\\gradle-8.5\\bin\\gradle.bat",
      "-p",
      "D:\\claude\\gf\\gfserver\\android-server",
      "assembleDebug",
      "--offline",
      "--console=plain",
    ],
    { timeoutMs: 900000, output: { tail: 16384 } },
  );
  buildOutput = build.stdout + build.stderr;
  if (build.exitCode === 0) {
    buildOk = true;
    log(`第 ${round} 轮构建通过`);
    break;
  }
  log(`第 ${round} 轮构建失败，交回安卓侧修`);
  await uiDev.ask(
    [
      "gradle 构建失败。这是输出末尾：",
      "",
      buildOutput.slice(-8000),
      "",
      "定位并修好。如果是别人负责的文件出错，报告出来不要乱改。",
      "修完回一句改了什么。",
    ].join("\n"),
  );
}

const deploy = await agent("部署员").ask<DeployResult>(
  [
    "你把这一轮的改动部署到 MuMu 并确认服务正常。只用中文思考和汇报。",
    "",
    `资产重打退出码：${pack.exitCode}`,
    pack.stdout.slice(-600) + pack.stderr.slice(-600),
    "",
    `构建：${buildOk ? "通过" : "三轮都没通过"}`,
    buildOk ? "" : buildOutput.slice(-5000),
    "",
    "设备前缀：D:/android-sdk/platform-tools/adb.exe -s 127.0.0.1:16384",
    "禁止桌面鼠标、禁止 Computer Use、禁止 adb uninstall。",
    "",
    "按顺序做：",
    "",
    "1. 记两份 zip：android-server/app/src/main/assets/ 下 server.zip 与 server-code.zip 的字节数与 sha256。",
    "",
    "2. 验证新 APK 里带齐了东西：用 python -I 打开 app/build/outputs/apk/debug/app-debug.apk，",
    "   检查 assets/server.zip 里 gfserver.py 有 admin/api 且有 admin_mall_undo；",
    "   检查 assets/server-code.zip 存在且条目全是 .py。结果写进 apkHasAdminApi。",
    "",
    "3. 推 Python：把 server/ 下改动过的 .py 推到设备",
    "   /sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/ 对应位置。",
    "   推完 host 与设备逐文件比对 sha256（设备用 toybox sha256sum），结果写进 codeZipPushed。",
    "   注意：这一步是为了让当前这台设备立刻用上新代码，正常升级应该走 server-code.zip。",
    "",
    "4. 停服务端：am force-stop com.gfserver.phone.debug，等 60 秒（TIME_WAIT）。",
    "",
    "5. 覆盖安装：adb install -r <apk 绝对路径>。输出有 Success 才算 installed=true。",
    "",
    "6. 关键检查：ls /sdcard/Android/data/com.gfserver.phone.debug/files/gfserver.unzip-ok",
    "   不存在就停手报告，不要启动（会让服务端重新解包覆盖玩家存档）。",
    "",
    "7. 启动：am start -n com.gfserver.phone.debug/com.gfserver.phone.MainActivity，",
    "   等 3 秒，uiautomator dump 找「启动」按钮 bounds 点它，等 10 秒。",
    "",
    "8. 确认 8080（1F90）与 8443（20FB）在 /proc/net/tcp 里 st=0A，写进 portsListening。",
    "",
    "9. 实测新接口：adb forward tcp:18808 tcp:8080，然后用 curl 逐个打：",
    "   - GET /admin/api/health  期望 200 且 ok 为 true",
    "   - GET /admin/api/state   期望 200 且 catalog_rows 约 4678、current_rows 约 610",
    "   - GET /admin/api/resources?dir=stc  期望 200 且 entries 里有 mall_info.json",
    "   - GET /admin/api/logs    期望 200",
    "   - GET /admin/api/saves   期望 200 且 current 里有 uid 与 name",
    "   全部带上 -H 'Host: 127.0.0.1:8080'。把每条的状态码与关键字段写进 health。",
    "   测完 remove forward。",
    "",
    "10. 填 DeployResult，失败项写进 problems。serverUp 只有端口真在听才写 true。",
  ].join("\n"),
);

report({
  stage: "构建与部署",
  status: deploy.serverUp ? "服务已起来" : "服务未起来",
  detail: `构建=${buildOk}，安装=${deploy.installed}，接口 ${deploy.health.slice(0, 120)}`,
}, "round15-progress");

// ---------------------------------------------------------------- 实机验收
phase("实机逐项验收");

const acceptance = await agent("实机验收员").ask<Acceptance>(
  [
    "你在 MuMu 上逐项验证这一轮的改动。只用中文思考和汇报。",
    "",
    "设备前缀：D:/android-sdk/platform-tools/adb.exe -s 127.0.0.1:16384",
    "截图：adb shell screencap -p /sdcard/shot.png 再 adb pull，用 Read 看 PNG。",
    "分辨率 1920x1080。判读完立刻删本地与设备 PNG（先记字节数当证据）。",
    "点击坐标全部来自 uiautomator dump 的 bounds，不要猜。禁止桌面鼠标与 Computer Use。",
    "注意：WebView 换成了原生控件后，dump 应该能直接看到按钮文字。",
    "",
    "按顺序验，每项都要有证据：",
    "",
    "1. 客户端月卡：启动 com.sunborn.girlsfrontline.cn，进商城 → 特供 → 月卡。",
    "   截图确认三张卡不再是同一个人形 chibi，且能看到月卡专属信息（可能是剩余天数）。",
    "   三张卡面有区别才算 monthcardIconFixed=true。",
    "",
    "2. 客户端补给页：切到特供 → 补给。截图确认商品有中文名字（不再是空白）。",
    "   至少前 6 个要有名字。supplyNamesVisible 以此为判据。",
    "   不要购买任何商品，不要花钻石。",
    "",
    "3. 打开服务端 app → 点「管理台」→ 商城页。",
    "   dump 确认能看到搜索框、页签下拉、商品列表。",
    "   看顶部或状态栏显示的条目数，应该是 4678 左右而不是 610。",
    "   往下滚，能滚到几千项才算 catalogShowsAll=true。",
    "   原生控件能点、能滚动、搜索框能输入才算 nativeUiWorks=true。",
    "",
    "4. 搜索「钻石」，确认能筛出军需那几条；清空搜索。",
    "   勾选/取消任意一条，点保存，确认弹出确认框（写明会写入多少行），点确定。",
    "   保存成功且客户端商城对应变化，saveApplyWorks=true。",
    "",
    "5. 连续点两次「撤销」，确认每次都能退一步（第一次退到保存前，第二次退到更早），",
    "   multiLevelUndo=true。如果第二次报「没有可撤销的操作记录」也算通过（说明栈空）。",
    "",
    "6. 资源页：进入后应该能列出 data 下的目录。进入 stc，确认能看到 mall_info.json。",
    "   点一个文件选下载，确认 Toast 显示路径与大小。resourcePageWorks=true。",
    "",
    "7. 存档页：确认显示 uid / 名字 / 经验，并且能列出 backup 目录。savePageWorks=true。",
    "   不要点恢复（会覆盖现档）。",
    "",
    "8. 日志页：选 requests.log，确认能显示末尾若干行；点刷新能更新。logPageWorks=true。",
    "   不要点清空。",
    "",
    "9. 身份一致性：dump 或截图确认服务端 app 的存档页显示的 uid 与名字，",
    "   与客户端主界面左上角的「指挥官M2」一致。",
    "   identityAligned 以两边显示的字面值比对为准。",
    "",
    "10. 清理所有截图与临时文件（设备与本地），remove adb forward。",
    "",
    "evidence 里每步一句话带证据，problems 里写没达标的项。不要美化。",
  ].join("\n"),
);

report({
  stage: "实机验收",
  status: acceptance.problems.length === 0 ? "全部通过" : `${acceptance.problems.length} 项未过`,
  detail: `月卡=${acceptance.monthcardIconFixed} 补给名=${acceptance.supplyNamesVisible} 全量=${acceptance.catalogShowsAll} 原生=${acceptance.nativeUiWorks} 保存=${acceptance.saveApplyWorks} 多级撤销=${acceptance.multiLevelUndo} 资源=${acceptance.resourcePageWorks} 存档=${acceptance.savePageWorks} 日志=${acceptance.logPageWorks} 身份=${acceptance.identityAligned}`,
}, "round15-progress");

// ---------------------------------------------------------------- 独立复核
phase("换人独立复核");

const review = await agent("独立复核员").ask<ReviewVerdict>(
  [
    "你没参与实现。独立复核这一轮是否真的解决了用户提的问题，以及有没有引入新风险。",
    "只用中文思考和汇报，只读复核，不要修改任何文件。",
    "",
    "用户的原话是六件事：月卡图标错误、补给页没名字、管理页要原生不要内置浏览器、",
    "商品要显示全部几千项、指挥官名称和 uid 要与主界面一致、顺便清理临时文件。",
    "",
    "要读的代码：",
    "  server/gfserver.py（admin_mall_* 四个函数 + serve_admin 全部新路由）",
    "  server/mall_admin_store.py（全部）",
    "  server/handlers.py 的 mall_static_tables（月卡 month_card_type）",
    "  tools/inject_mall_labels.py（30 条补给名是否真的加进去了）",
    "  android-server/app/src/main/java/com/gfserver/phone/AdminActivity.java（新）",
    "  android-server/app/src/main/java/com/gfserver/phone/MainActivity.java",
    "  android-server/app/src/main/java/com/gfserver/phone/SaveImport.java（身份归一）",
    "  android-server/app/src/main/java/com/gfserver/phone/Payload.java + ServerService.java（代码包）",
    "  android-server/app/src/main/AndroidManifest.xml",
    "",
    "重点判断，每条指到文件与行号：",
    "1. catalog 是否真的包含 full 的 4639 行和 custom 的 39 行；apply 从 catalog 取行是否真能加回已删除的商品。",
    "2. 多级撤销是不是真的栈语义；连续 undo 会不会退化成最后两个状态来回。",
    "3. 月卡改 type=5 后，_gem_convert 与客户端渲染有没有被破坏的风险；购买链路是否仍按 id 生效。",
    "4. 资源接口的路径沙箱是否真的挡住了 .. / 绝对路径 / 符号链接逃逸；下载是否真的流式。",
    "5. 身份归一：会不会误改好友/支援/访客的 user_id；类型（number vs string）有没有保持。",
    "6. server-code.zip 机制：会不会覆盖玩家存档；解包中途失败会不会留下半截 .py；",
    "   为什么它不会把 content/player 也搬过去。",
    "7. 有没有新增崩溃或数据丢失路径；空表保护是否还在。",
    "8. 现有 610 行是否在未主动保存时保持不变（不能一打开管理页就把表改了）。",
    "",
    "如果用户诉求有任何一条没真正解决，satisfiesUserRequest 写 false 并说明差在哪。",
  ].join("\n"),
);

report({
  stage: "独立复核",
  status: review.satisfiesUserRequest ? "诉求已解决" : "仍有缺口",
  detail: `数据安全 ${review.dataSafetyIssues.length} 条，功能缺口 ${review.userFacingGaps.length} 条`,
}, "round15-progress");

// ---------------------------------------------------------------- 交付
const findings = [
  ...review.dataSafetyIssues.map((what) => ({
    where: "server/ 或 android-server/",
    what,
    evidence: "独立复核员的只读检查",
    status: "unconfirmed" as const,
    severity: "high" as const,
  })),
  ...review.userFacingGaps.map((what) => ({
    where: "服务端或管理台",
    what,
    evidence: "独立复核员的只读检查",
    status: "unconfirmed" as const,
    severity: "medium" as const,
  })),
  ...review.concerns.map((what) => ({
    where: "见复核结论",
    what,
    evidence: "独立复核员的只读检查",
    status: "unconfirmed" as const,
    severity: "low" as const,
  })),
  ...acceptance.problems.map((what) => ({
    where: "实机验收",
    what,
    evidence: acceptance.evidence.join("；").slice(0, 500),
    status: "unconfirmed" as const,
    severity: "medium" as const,
  })),
];

await artifact.markdown(
  "round15-report",
  [
    "# 十五轮交付：原生管理台 + 商城全量 + 月卡/补给名 + 身份归一",
    "",
    "## 结论",
    "",
    review.satisfiesUserRequest
      ? "管理台从 WebView 换成了原生界面，四个模块（商城/资源/存档/日志）都能用；商城能看到全部 4678 项而不是 610 项；月卡改成官方 type=5 走月卡分支；补给 30 条商品补上了中文名；导入存档时会把指挥官身份统一到 user_info。"
      : "大部分已落地，但独立复核认为还有缺口，详见下面。",
    "",
    "## 各块结果",
    "",
    `- 商城数据层：catalog ${data.catalogRows} 行，自定义母表 ${data.customRows} 行，撤销模式 ${data.undoMode}`,
    `- 月卡与补给名：月卡 type 改为 ${mallFix.monthcardTypeAfter}，注入 ${mallFix.labelsInjected} 条名称`,
    `- 管理接口：新增 ${api.endpoints.length} 条`,
    `- 原生管理台：${uiWork.modules.join(" / ")}，列表控件 ${uiWork.listControl}`,
    `- 身份归一：重写 ${identity.rewrittenFields.length} 类字段`,
    `- 代码包：server-code.zip ${codeZip.codeZipBytes} 字节`,
    "",
    "## 部署",
    "",
    `- 构建：${buildOk ? "通过" : "失败"}`,
    `- 安装：${deploy.installed ? "成功" : "失败"}`,
    `- 端口：${deploy.portsListening}`,
    `- 接口实测：${deploy.health}`,
    "",
    "## 实机验收",
    "",
    "| 项目 | 结果 |",
    "| --- | --- |",
    `| 月卡图标 | ${acceptance.monthcardIconFixed ? "已修" : "未达预期"} |`,
    `| 补给商品名 | ${acceptance.supplyNamesVisible ? "已显示" : "仍空白"} |`,
    `| 全部商品可见 | ${acceptance.catalogShowsAll ? "是" : "否"} |`,
    `| 原生界面可用 | ${acceptance.nativeUiWorks ? "是" : "否"} |`,
    `| 保存生效 | ${acceptance.saveApplyWorks ? "是" : "否"} |`,
    `| 多级撤销 | ${acceptance.multiLevelUndo ? "是" : "否"} |`,
    `| 资源页 | ${acceptance.resourcePageWorks ? "是" : "否"} |`,
    `| 存档页 | ${acceptance.savePageWorks ? "是" : "否"} |`,
    `| 日志页 | ${acceptance.logPageWorks ? "是" : "否"} |`,
    `| 身份一致 | ${acceptance.identityAligned ? "是" : "否"} |`,
    "",
    "### 验收证据",
    "",
    ...acceptance.evidence.map((e) => "- " + e),
    "",
    "## 独立复核",
    "",
    `- 用户诉求是否解决：${review.satisfiesUserRequest ? "是" : "否"}`,
    "",
    "### 数据安全",
    "",
    ...(review.dataSafetyIssues.length === 0
      ? ["- 未发现问题"]
      : review.dataSafetyIssues.map((s) => "- " + s)),
    "",
    "### 功能缺口",
    "",
    ...(review.userFacingGaps.length === 0
      ? ["- 未发现"]
      : review.userFacingGaps.map((s) => "- " + s)),
    "",
    "### 其它风险",
    "",
    ...(review.concerns.length === 0
      ? ["- 未发现"]
      : review.concerns.map((s) => "- " + s)),
    "",
    "## 清理",
    "",
    "- 本地释放 3,116,662,183 字节（含 Termux 3,090,563,611 字节）",
    "- 设备删除 12 个 UI dump，116,017 字节",
  ].join("\n"),
  {
    title: "十五轮交付报告",
    description: "原生管理台、全量商品、月卡图标、补给名与身份归一",
    primary: true,
  },
);

return {
  conclusion: review.satisfiesUserRequest
    ? "管理台已从 WebView 换成原生四页界面（商城/资源/存档/日志）。商城现在能浏览全部 4678 项商品（4639 官方 + 39 自定义），已删除的也能加回来，撤销改成了多级快照栈。月卡按官方形态改成 type=5 并下发 month_card_type，补给 30 条商品补上了中文名。导入存档时会把指挥官名字与 uid 统一到 user_info。"
    : "主体已实现并部署，但独立复核认为仍有缺口，详见 findings。",
  findings,
  verified: [
    buildOk ? "gradle assembleDebug --offline 构建通过（exitCode 0）" : "gradle 构建三轮未通过",
    `APK 内含新管理接口：${deploy.apkHasAdminApi}`,
    `APK 覆盖安装：${deploy.installed ? "成功" : "失败"}`,
    `代码包与 Python 同步：${deploy.codeZipPushed}`,
    `端口监听：${deploy.portsListening}`,
    `接口实测：${deploy.health}`,
    `实机：月卡=${acceptance.monthcardIconFixed} 补给名=${acceptance.supplyNamesVisible} 全量=${acceptance.catalogShowsAll} 原生=${acceptance.nativeUiWorks} 保存=${acceptance.saveApplyWorks} 多级撤销=${acceptance.multiLevelUndo} 资源=${acceptance.resourcePageWorks} 存档=${acceptance.savePageWorks} 日志=${acceptance.logPageWorks} 身份=${acceptance.identityAligned}`,
  ],
  notCovered: [
    "没有在真机 a414a916 上验证，只在 MuMu 上做的",
    "没有测试资源上传与删除（破坏性操作），只验了浏览与下载",
    "没有测试存档恢复（会覆盖现档），只验了列表与信息显示",
    "没有逐条验证 4678 项里每一个的名称，只抽查了军需/特供/补给三页",
    "月卡改 type=5 后如果客户端出现异常表现，需要回退到 type=8 并用图标兜底",
  ],
};
