// 十四轮 B：修好服务端商城配置入口的可用性缺陷
// 上一轮（dwfrun-e560488c）已加好入口按钮与管理页，但 WebView 里 confirm() 被吞，
// 保存/撤销/恢复全部点不动；且 APK 内 server.zip 是旧包。

interface FixResult {
  /** 改动过的文件，带行号范围 */
  changedFiles: string[];
  /** 逐条说明修了哪个缺陷、改成什么样 */
  fixes: string[];
  /** 怎么证明改对了（语法检查、命令输出、代码依据） */
  howConfirmed: string;
  notes: string;
}

interface DeployResult {
  /** 重打后的 server.zip 大小与 sha256 */
  assetZip: string;
  /** 新 APK 的 sha256 与字节数 */
  apk: string;
  /** APK 内的 server.zip 是否已含 /admin 路由 */
  apkHasAdmin: string;
  installed: boolean;
  pythonSynced: string;
  unzipMarkerPresent: boolean;
  serverUp: boolean;
  portsListening: string;
  adminProbe: string;
  problems: string[];
}

interface Acceptance {
  buttonVisible: boolean;
  pageOpened: boolean;
  /** 点保存时是否弹出确认对话框 */
  confirmDialogWorks: boolean;
  /** 取消勾选一条再保存，商品数是否真的减少 */
  saveWorks: boolean;
  /** 点撤销后商品数是否真的回到原值 */
  undoWorks: boolean;
  /** 撤销能否撤回一次「恢复官方全集」而不需要重启 */
  undoAfterRestoreWorks: boolean;
  clientShopIntact: boolean;
  evidence: string[];
  problems: string[];
}

interface ReviewVerdict {
  satisfiesUserRequest: boolean;
  dataSafetyIssues: string[];
  userFacingGaps: string[];
  concerns: string[];
}

artifact.table("round14b-progress", {
  title: "修复阶段结果",
  columns: [
    { field: "stage", label: "阶段" },
    { field: "status", label: "结果" },
    { field: "detail", label: "说明" },
  ],
});

// ---------------------------------------------------------------- 阶段一
phase("修好对话框与数据安全");

const androidDev = agent("安卓侧修复");
const serverDev = agent("服务端侧修复");

const [androidFix, serverFix] = await Promise.all([
  androidDev.ask<FixResult>(
    [
      "你修安卓服务端 app 里商城配置页的三个缺陷。只用中文思考和汇报。",
      "",
      "要改的文件：",
      "  D:/claude/gf/gfserver/android-server/app/src/main/java/com/gfserver/phone/MallAdminActivity.java",
      "  D:/claude/gf/gfserver/android-server/app/src/main/java/com/gfserver/phone/MainActivity.java",
      "",
      "缺陷一（阻断用户操作，最高优先级）：",
      "MallAdminActivity.java 第 96 行只调了 webView.setWebViewClient(...)，",
      "没有 setWebChromeClient。实测在设备上点「撤销上次保存」按钮，",
      "界面毫无反应、不弹任何对话框、不发请求。",
      "已确认原因是页面 JS 里调用的 confirm() 在没有 WebChromeClient 时被静默吞掉，返回 false。",
      "修法：新增 WebChromeClient，实现三个方法，全部用 android.app.AlertDialog 承接",
      "（工程 android.useAndroidX=false，绝对不能用 androidx.appcompat 的 AlertDialog）：",
      "  onJsAlert：setMessage 后给一个「确定」按钮，点确定调 result.confirm()",
      "  onJsConfirm：给「确定」与「取消」，分别 result.confirm() 与 result.cancel()",
      "  onJsPrompt：用一个 EditText 承接默认值，确定调 result.confirm(输入内容)，取消调 result.cancel()",
      "三个方法都必须返回 true（表示已处理）。",
      "对话框被返回键或点外部取消时，也要调 result.cancel()，否则 JS 会永远卡住。",
      "注意：AlertDialog 一定要用 Activity 作 context，不要用 getApplicationContext。",
      "",
      "缺陷二（HTTP 错误码被误报成已加载）：",
      "现在只覆写了 onReceivedError（传输层错误），没覆写 onReceivedHttpError。",
      "管理页返回 404 或 500 时状态栏仍显示「已加载」。",
      "修法：加 onReceivedHttpError 覆写，只处理 request.isForMainFrame() 的情况，",
      "把 mainFrameError 置 true，并在状态栏显示「管理页返回 HTTP 状态码 N」，",
      "同时把「重试」按钮显示出来。",
      "",
      "缺陷三（窄屏下第 5 个按钮可能被压成 0 宽）：",
      "MainActivity.java 把 5 个 Button 顺序放进一个不可滚动的水平 LinearLayout，",
      "每个按钮没有 weight，也没有外层 HorizontalScrollView。",
      "在 360dp 宽的竖屏上 5 个按钮的 AT_MOST 宽度会被逐个递减，",
      "最后一个「商城配置」可能测得 0 宽，用户点不到。",
      "修法：把那行按钮的容器换成一个 android.widget.HorizontalScrollView",
      "（setHorizontalScrollBarEnabled(false)），里面再放原来的 LinearLayout(row)。",
      "注意保持 root.addView 的调用位置与 LayoutParams 不变，只是把 row 塞进 ScrollView 再 add 进去。",
      "不要改任何按钮的文字与点击逻辑。",
      "",
      "硬约束：",
      "- 只能用 Read / Write / Edit 工具改文件。用 Bash 写 .java 会被 Mimosa 钩子拦下。",
      "- 不动 build.gradle / settings.gradle / gradle.properties。",
      "- 不运行 gradle，构建交给下一步。",
      "- 不要动 MallAdminActivity 的端口探测、错误页、onDestroy 清理逻辑，那些是对的。",
      "",
      "改完逐项自查：import 是否都加了（android.webkit.WebChromeClient、android.webkit.JsResult、",
      "android.webkit.JsPromptResult、android.widget.AlertDialog、android.widget.EditText、",
      "android.widget.HorizontalScrollView），有没有任何 androidx 引用，",
      "三个 override 的方法签名是否与 Android API 完全一致。",
      "把「我凭什么认为能编译」写进 howConfirmed，不要只写应该没问题。",
    ].join("\n"),
  ),

  serverDev.ask<FixResult>(
    [
      "你修服务端商城管理接口的三个数据安全缺陷。只用中文思考和汇报。",
      "",
      "要改的文件：",
      "  D:/claude/gf/gfserver/server/gfserver.py",
      "  D:/claude/gf/gfserver/server/mall_admin_store.py",
      "",
      "先自己用 grep 定位这些函数，不要凭行号：",
      "  admin_mall_apply、admin_mall_restore、admin_mall_undo、ADMIN_MALL_HTML、serve_admin",
      "  mall_admin_store 里的 load_mall / load_full / write_mall / backup_auto、backup_before_restore",
      "",
      "缺陷一（会一键清空商城，最高优先级）：",
      "管理页的 S.items 初始是空数组。如果 /admin/api/state 请求失败，页面只 toast 一句，",
      "保存按钮仍然可点；此时 keep 是空数组，长度 0 不小于 items 长度 0，",
      "连确认框都跳过，直接 POST apply；服务端用空 keep 过滤出 0 行，把 mall_info.json 写成空数组。",
      "修法两侧都做：",
      "  后端：admin_mall_apply 里，如果 keep 过滤后得到 0 行、而当前表本身非空，",
      "        就抛 AdminError，文案「拒绝把商城清空：keep 为空但当前表有 N 行」。",
      "        保留一个逃生口：请求体里带 force 为 true 时仍然允许清空。",
      "        这需要 serve_admin 里多读一个字段并传给 admin_mall_apply（加一个 force 参数，默认 False）。",
      "  前端：ADMIN_MALL_HTML 的 JS 里，在渲染与保存逻辑中，当 S.items 长度为 0 时，",
      "        把保存按钮 disabled 设为 true，并在状态行提示「商品列表未加载，请先点刷新」。",
      "        刷新成功拿到数据后再恢复可用。",
      "",
      "缺陷二（撤销无法撤回一次恢复）：",
      "现在 admin_mall_undo 只读 mall_info.auto.bak，而 auto.bak 只有 apply 会更新，",
      "restore 不更新它。所以用户点「恢复官方全集」之后再点「撤销上次保存」，",
      "会用一份陈旧的 apply 前快照覆盖掉 4639 行的官方表，按钮语义和实际行为完全不符。",
      "修法：引入一个统一的「上一步快照」文件，路径 data/stc/mall_info.prev.bak。",
      "  在 mall_admin_store.py 里加两个函数：",
      "    backup_prev()：把当前 mall_info.json 复制到 mall_info.prev.bak，必须原子写",
      "                  （先写 mall_info.prev.bak.tmp，再 os.replace 到目标）。",
      "    load_prev(default=None)：读 mall_info.prev.bak，解析失败返回 default。",
      "  admin_mall_apply 与 admin_mall_restore 在 write_mall 之前都先调 backup_prev()。",
      "  admin_mall_undo 改成从 load_prev() 恢复（保留原来的 auto.bak 作为回退来源：",
      "    prev.bak 不存在时再试 auto.bak，两者都没有才抛「没有可撤销的操作记录」）。",
      "  undo 自己写回之前也要先 backup_prev()，这样连续点撤销能一步步往回走。",
      "  restore 原有的 backup_before_restore() 保留，作为第二层保险，不要删。",
      "  HTML 里那个按钮的文字从「撤销上次保存」改成「撤销上一步操作」，",
      "  confirm 文案改成「撤销上一次保存或恢复，回到之前的状态？」。",
      "",
      "缺陷三（备份不是原子写）：",
      "mall_admin_store.py 里 backup_auto 与 backup_before_restore 现在用 shutil.copyfile 直接覆盖目标。",
      "拷贝中途进程被杀会留下半截 JSON，之后 undo 解析失败，这一层撤销就没了，",
      "而且错误提示会误导成「没有可撤销的保存记录」。",
      "修法：三个备份函数（backup_auto、backup_before_restore、新增的 backup_prev）",
      "统一走一个私有辅助函数 _atomic_copy(src, dst)：",
      "  先复制到 dst + .tmp，用 os.replace(tmp, dst) 落盘；失败时删掉 tmp 再抛出。",
      "",
      "硬约束：",
      "- 只能用 Read / Write / Edit 工具改文件；用 Bash 写 .py 会被 Mimosa 钩子拦下。",
      "- ADMIN_MALL_HTML 是 r\"\"\" 原始字符串，改里面的 JS 时注意不要出现连续三个双引号。",
      "- 不要改 admin_mall_apply 的 keep 过滤语义（除了上面说的空表保护）。",
      "- 不要删 mall_info_full.json 相关代码，也不要删 auto.bak 相关代码。",
      "- 不要重启服务端、不要碰设备，部署交给下一步。",
      "",
      "改完做语法检查，两条都要过并把输出原文写进 howConfirmed：",
      "  python -I -c \"import ast,io;ast.parse(io.open(r'D:/claude/gf/gfserver/server/gfserver.py',encoding='utf-8').read());print('gfserver ok')\"",
      "  python -I -c \"import ast,io;ast.parse(io.open(r'D:/claude/gf/gfserver/server/mall_admin_store.py',encoding='utf-8').read());print('store ok')\"",
      "",
      "再补一条自检：用 python -I 读 gfserver.py 的源码文本，确认 ADMIN_MALL_HTML 里",
      "同时存在 undo、restore、save 三个按钮 id，且字符串没有被提前截断（能正常 ast.parse 就说明没截断）。",
    ].join("\n"),
  ),
]);

report({
  stage: "代码修复",
  status: "完成",
  detail: `安卓侧 ${androidFix.fixes.length} 项，服务端侧 ${serverFix.fixes.length} 项`,
}, "round14b-progress");

// ---------------------------------------------------------------- 阶段二
phase("重打资产并构建部署");

// APK 里的 server.zip 是 11-07 的旧包，里面没有 /admin 路由，
// 全新安装会永远停在「服务端未启动」。构建前必须重新打包。
const pack = await world.run(
  "python",
  ["-I", "D:\\claude\\gf\\gfserver\\android-server\\tools\\make_assets.py"],
  { timeoutMs: 600000, output: { tail: 8192 } },
);
log(`重打 server.zip 退出码 ${pack.exitCode}：${pack.stdout.trim().slice(-300)}`);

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
  log(`第 ${round} 轮构建失败，把错误交回安卓侧修`);
  await androidDev.ask(
    [
      "gradle 构建失败。这是输出末尾：",
      "",
      buildOutput.slice(-8000),
      "",
      "定位并修好你写的 Java 或 Manifest。只改你负责的文件，不要动 gradle 配置。",
      "修完回一句改了什么。",
    ].join("\n"),
  );
}

const deploy = await agent("打包部署员").ask<DeployResult>(
  [
    "你把改好的服务端 app 重新部署到 MuMu，并确认新装的 APK 真的自带管理页。只用中文思考和汇报。",
    "",
    `资产重打：退出码 ${pack.exitCode}`,
    pack.stdout.slice(-800) + pack.stderr.slice(-800),
    "",
    `构建：${buildOk ? "通过" : "三轮都没通过"}`,
    buildOk ? "" : buildOutput.slice(-5000),
    "",
    "设备命令前缀固定：D:/android-sdk/platform-tools/adb.exe -s 127.0.0.1:16384",
    "禁止桌面鼠标、禁止 Computer Use、禁止 adb uninstall。",
    "",
    "按顺序做，每步如实记录，不要假装成功：",
    "",
    "1. 记资产：D:/claude/gf/gfserver/android-server/app/src/main/assets/server.zip",
    "   的字节数与 sha256，写进 assetZip。应该比之前的 167742609 字节新。",
    "",
    "2. 关键验证：确认新 APK 里真的带了管理页。",
    "   用 python -I 读 D:/claude/gf/gfserver/android-server/app/build/outputs/apk/debug/app-debug.apk",
    "   里的 assets/server.zip，解出 gfserver.py 前若干字节，grep 是否有 admin/api 字样，",
    "   以及是否有 mall_admin_store.py 这个条目。结果写进 apkHasAdmin。",
    "   参考做法（在 Bash 里执行，不要把这段写进任何 .py 文件）：",
    "     python -I -c \"import zipfile,io;apk=zipfile.ZipFile(r'D:/claude/gf/gfserver/android-server/app/build/outputs/apk/debug/app-debug.apk');inner=zipfile.ZipFile(io.BytesIO(apk.read('assets/server.zip')));names=inner.namelist();data=inner.read('gfserver.py').decode('utf-8','replace');print('files',len(names));print('has_store','mall_admin_store.py' in names);print('admin_hits',data.count('admin/api'));print('has_undo','admin_mall_undo' in data)\"",
    "   期望 has_store=True、admin_hits 大于 5、has_undo=True。不达标就停下报告。",
    "",
    "3. 推 Python：server/gfserver.py 与 server/mall_admin_store.py 推到",
    "   /sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/ ，推完用",
    "   host sha256sum 与设备 toybox sha256sum 逐文件比对，结果写进 pythonSynced。",
    "",
    "4. 停服务端：adb shell am force-stop com.gfserver.phone.debug，等 60 秒",
    "   （8080 有 TIME_WAIT，SO_REUSEADDR 已移除，起太快会 Errno 98）。",
    "",
    "5. 覆盖安装：adb install -r D:/claude/gf/gfserver/android-server/app/build/outputs/apk/debug/app-debug.apk",
    "   输出有 Success 才算 installed=true。",
    "",
    "6. 关键检查：adb shell ls /sdcard/Android/data/com.gfserver.phone.debug/files/gfserver.unzip-ok",
    "   不存在就立刻停手，不要启动服务端，写进 problems 并报告——",
    "   标记不在会让服务端重新解包，把玩家存档和刚推的 Python 一起冲回旧快照。",
    "",
    "7. 启动：am start -n com.gfserver.phone.debug/com.gfserver.phone.MainActivity",
    "   等 3 秒，uiautomator dump 找「启动」按钮的 bounds 点它（它不一定还在原位，必须 dump）。",
    "   等服务起来。",
    "",
    "8. 确认 8080（十六进制 1F90）与 8443（20FB）在 /proc/net/tcp 里 st=0A，写进 portsListening。",
    "",
    "9. 实测管理页：adb forward tcp:18808 tcp:8080，",
    "   curl -s -o NUL -w \"%{http_code}\" -H \"Host: 127.0.0.1:8080\" http://127.0.0.1:18808/admin/api/state",
    "   期望 200，再确认返回 JSON 里 pages 长度 29、items 长度 610 左右，写进 adminProbe。",
    "   测完 adb forward --remove tcp:18808。",
    "",
    "10. 填 DeployResult。serverUp 只有端口真的在听才写 true。",
  ].join("\n"),
);

report({
  stage: "资产重打与部署",
  status: deploy.serverUp ? "服务已起来" : "服务未起来",
  detail: `APK 内含管理页=${deploy.apkHasAdmin}，安装=${deploy.installed}，端口 ${deploy.portsListening}`,
}, "round14b-progress");

// ---------------------------------------------------------------- 阶段三
phase("实机确认保存和撤销真的生效");

const acceptance = await agent("实机验收员").ask<Acceptance>(
  [
    "你在 MuMu 上验证商城配置页的保存与撤销是否真的可用。只用中文思考和汇报。",
    "",
    "设备命令前缀：D:/android-sdk/platform-tools/adb.exe -s 127.0.0.1:16384",
    "截图：adb shell screencap -p /sdcard/shot.png 再 adb pull 到本地，用 Read 看 PNG。",
    "PNG 实际分辨率 1920x1080。判读完立刻删本地 PNG（先记路径与字节数当证据）。",
    "所有点击坐标来自 adb shell uiautomator dump 的 bounds，不要猜。",
    "禁止桌面鼠标与 Computer Use。",
    "",
    "数据集口：adb forward tcp:18808 tcp:8080 后",
    "  curl -s -H \"Host: 127.0.0.1:8080\" http://127.0.0.1:18808/admin/api/state",
    "数返回 JSON 里 items 数组长度，这是判断保存/撤销是否生效的客观依据。",
    "测完 adb forward --remove tcp:18808。",
    "",
    "按顺序做：",
    "",
    "1. am start -n com.gfserver.phone.debug/com.gfserver.phone.MainActivity",
    "   uiautomator dump 找「商城配置」按钮，点它。buttonVisible 以 dump 里真的看到为真。",
    "",
    "2. 等 4 秒，dump 确认管理页加载出来（能看到「商城管理」标题与保存/撤销/恢复三个按钮），",
    "   pageOpened=true。注意「已加载」这个状态文字不能作为唯一依据，要看页面内容本身。",
    "",
    "3. 记 N1 = 当前 items 长度。",
    "",
    "4. 测确认框：在页面里取消勾选任意一条商品（点一行的复选框），然后点「保存」。",
    "   这一步的关键是看有没有弹出确认对话框。",
    "   点完 1.5 秒内 dump 一次，如果弹出对话框，dump 里会出现新的窗口或「确定」「取消」按钮。",
    "   看到对话框才算 confirmDialogWorks=true。",
    "   如果弹了，点「确定」；如果没弹，如实记 false，并说明 dump 到了什么。",
    "",
    "5. 等 2 秒，重新请求 state，记 N2。",
    "   如果 dialog 正常且点了确定，N2 应该等于 N1 减 1（取消勾选一条=删掉一条）。",
    "   只要 N2 不等于 N1，就是保存真的落盘了，saveWorks=true。",
    "   如果 N2 等于 N1，saveWorks=false，把当时的界面状态记进 problems。",
    "",
    "6. 测撤销：点「撤销上一步操作」，应该弹确认框，点「确定」。",
    "   等 2 秒请求 state，记 N3。如果 N3 回到 N1，undoWorks=true。",
    "",
    "7. 测撤销能否撤回恢复（这一步要小心，但必须验）：",
    "   先记当前 N3。点「恢复官方全集」，确认框点「确定」，等 3 秒，",
    "   请求 state 记 N4，应该接近 4639。",
    "   然后点「撤销上一步操作」，确认框点「确定」，等 3 秒，请求 state 记 N5。",
    "   如果 N5 回到 N3，说明撤销能撤回恢复，undoAfterRestoreWorks=true。",
    "   这一步会短暂把商城换成官方全集，但马上撤销回来；如果撤销失败，",
    "   立刻用 adb forward 后的 curl 调 /admin/api/state 确认现状，",
    "   并在 problems 里写清楚当前多少行、需要人工从哪个备份恢复。",
    "   这是验证数据安全的关键一步，不能跳过。",
    "",
    "8. 客户端回归：回桌面启动 com.sunborn.girlsfrontline.cn，进商城看军需 6 档钻石与特供月卡还在。",
    "   只截图，不购买、不花钻石。clientShopIntact 只有两页都确认后才写 true。",
    "",
    "9. 清理：删掉设备与本地所有截图、adb forward --remove tcp:18808。",
    "",
    "把每步真实结果写进 evidence，失败写进 problems。不要为了好看把没做到的写成达标。",
  ].join("\n"),
);

report({
  stage: "实机验收",
  status: acceptance.problems.length === 0 ? "全部通过" : `${acceptance.problems.length} 项未过`,
  detail: `确认框=${acceptance.confirmDialogWorks}，保存=${acceptance.saveWorks}，撤销=${acceptance.undoWorks}，撤销撤回恢复=${acceptance.undoAfterRestoreWorks}，客户端商城=${acceptance.clientShopIntact}`,
}, "round14b-progress");

// ---------------------------------------------------------------- 阶段四
phase("换人独立复核");

const review = await agent("独立复核员").ask<ReviewVerdict>(
  [
    "你没参与实现。独立复核两件事：一是用户说的「服务端没有切换商店物品的按钮」是否真的解决了，",
    "二是这轮修的东西有没有引入新问题。只用中文思考和汇报。只读复核，不要修改任何文件。",
    "",
    "要读的代码：",
    "  D:/claude/gf/gfserver/android-server/app/src/main/java/com/gfserver/phone/MallAdminActivity.java",
    "  D:/claude/gf/gfserver/android-server/app/src/main/java/com/gfserver/phone/MainActivity.java",
    "  D:/claude/gf/gfserver/android-server/app/src/main/AndroidManifest.xml",
    "  D:/claude/gf/gfserver/server/gfserver.py 里的 admin_mall_apply、admin_mall_restore、",
    "    admin_mall_undo、serve_admin、ADMIN_MALL_HTML 里 undo/restore/save 三个按钮与 JS",
    "  D:/claude/gf/gfserver/server/mall_admin_store.py 全部",
    "",
    "重点判断，每条都要指到文件与行号：",
    "1. WebChromeClient 的三个回调实现是否正确：JsResult 有没有在每条路径上都 confirm 或 cancel",
    "   （漏掉会让页面 JS 永久挂起）；AlertDialog 用哪个 context；有没有 androidx 引用。",
    "2. 就算用户点对话框的取消或按返回键，JS 会不会被卡死。",
    "3. 空 keep 的保护是否真的挡住了清空商城；force 逃生口会不会被前端误用。",
    "4. 新的 mall_info.prev.bak 机制：apply 与 restore 是否都在写之前备份；",
    "   undo 是否真的优先读 prev.bak；连续两次 undo 会不会互相覆盖；",
    "   restore 之后 undo 是否真的能撤回到 restore 之前的状态。",
    "5. 三个备份函数是否都改成了原子写；os.replace 在同一文件系统内是否成立。",
    "6. MainActivity 的 HorizontalScrollView 改动有没有破坏原有四个按钮的点击。",
    "7. 有没有引入崩溃风险或数据丢失路径。",
    "8. 现在还有没有任何一条路径能让用户点一下就把商城清空或永久丢失自定义商品行。",
    "",
    "如果你认为用户的诉求没有真正解决，satisfiesUserRequest 写 false 并说清楚差在哪。",
    "concerns 里每一条都要具体，不要泛泛而谈。",
  ].join("\n"),
);

report({
  stage: "独立复核",
  status: review.satisfiesUserRequest ? "诉求已解决" : "仍有缺口",
  detail: `数据安全 ${review.dataSafetyIssues.length} 条，功能缺口 ${review.userFacingGaps.length} 条`,
}, "round14b-progress");

// ---------------------------------------------------------------- 交付
const findings = [
  ...review.dataSafetyIssues.map((what) => ({
    where: "server/gfserver.py",
    what,
    evidence: "独立复核员的只读检查",
    status: "unconfirmed" as const,
    severity: "high" as const,
  })),
  ...review.userFacingGaps.map((what) => ({
    where: "android-server/app/src/main/java/com/gfserver/phone/",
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
  "round14b-report",
  [
    "# 服务端商城配置入口：修复交付",
    "",
    "## 结论",
    "",
    review.satisfiesUserRequest
      ? "服务端 app 的「商城配置」入口现在可用了：点开是完整管理页，保存、撤销、确认框都能正常工作，客户端商城数据完好。"
      : "入口已可用，但独立复核认为仍有缺口，详见下面。",
    "",
    "- 安卓侧修复：" + androidFix.fixes.length + " 项",
    ...androidFix.fixes.map((f) => "  - " + f),
    "- 服务端侧修复：" + serverFix.fixes.length + " 项",
    ...serverFix.fixes.map((f) => "  - " + f),
    "",
    "## 部署",
    "",
    "- 重打的 server.zip：" + deploy.assetZip,
    "- APK 内含管理页：" + deploy.apkHasAdmin,
    "- 安装：" + (deploy.installed ? "成功" : "失败"),
    "- Python 同步：" + deploy.pythonSynced,
    "- 端口：" + deploy.portsListening,
    "- 管理页接口：" + deploy.adminProbe,
    "",
    "## 实机验收",
    "",
    "| 项目 | 结果 |",
    "| --- | --- |",
    "| 按钮可见 | " + (acceptance.buttonVisible ? "是" : "否") + " |",
    "| 管理页打开 | " + (acceptance.pageOpened ? "是" : "否") + " |",
    "| 确认框弹出 | " + (acceptance.confirmDialogWorks ? "是" : "否") + " |",
    "| 保存生效 | " + (acceptance.saveWorks ? "是" : "否") + " |",
    "| 撤销生效 | " + (acceptance.undoWorks ? "是" : "否") + " |",
    "| 撤销可撤回恢复 | " + (acceptance.undoAfterRestoreWorks ? "是" : "否") + " |",
    "| 客户端商城完好 | " + (acceptance.clientShopIntact ? "是" : "否") + " |",
    "",
    "### 验收证据",
    "",
    ...acceptance.evidence.map((e) => "- " + e),
    "",
    "## 独立复核",
    "",
    "- 用户诉求是否解决：" + (review.satisfiesUserRequest ? "是" : "否"),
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
  ].join("\n"),
  {
    title: "服务端商城配置入口：修复交付",
    description: "确认框、保存、撤销的实机验证与数据安全加固",
    primary: true,
  },
);

return {
  conclusion: review.satisfiesUserRequest
    ? "服务端 app 的「商城配置」按钮现在真正可用了。上一轮的问题是 WebView 没有 WebChromeClient，页面里的 confirm() 被静默吞掉，导致保存/撤销/恢复三个按钮全部点不动；这轮补上了对话框承接，并重打了 APK 内置的 server.zip（之前是旧包，全新安装会认不到管理页）。同时加了四道数据安全保护：空列表禁止保存、统一的上一步快照让撤销能撤回恢复、备份改成原子写、HTTP 错误码不再谎报已加载。"
    : "商城配置入口已修好并部署，但独立复核认为仍有缺口，详见 findings。",
  findings,
  verified: [
    buildOk ? "gradle assembleDebug --offline 构建通过（exitCode 0）" : "gradle 构建三轮未通过",
    `APK 内含管理页：${deploy.apkHasAdmin}`,
    `APK 覆盖安装：${deploy.installed ? "成功" : "失败"}`,
    `Python 同步：${deploy.pythonSynced}`,
    `端口监听：${deploy.portsListening}`,
    `管理页接口：${deploy.adminProbe}`,
    `实机：确认框=${acceptance.confirmDialogWorks}，保存=${acceptance.saveWorks}，撤销=${acceptance.undoWorks}，撤销撤回恢复=${acceptance.undoAfterRestoreWorks}，客户端商城=${acceptance.clientShopIntact}`,
  ],
  notCovered: [
    "没有在真机 a414a916 上验证，只在 MuMu 上做的",
    "没有覆盖 29 个页签里的每一个，只抽查了军需与特供两页",
    "没有测试 force 清空逃生口——那是后端接口参数，前端不提供入口",
  ],
};
