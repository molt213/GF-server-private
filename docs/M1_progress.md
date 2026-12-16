# M1 进度报告 —— 2026-10-01（进行中，约 80%）

## 目标（用户口径）
**最终交付物是 APK**：原版安卓客户端不改包 + 本地移植（可改游戏内容）。M1 验收 =
客户端过版本闸门 + 服务器列表，停在 SDK 登录页且能提交。

## 已打通（全部实测）

### 1. 设备侧重定向（MuMu NX，Android 15）
- root：`MuMuManager setting -v 0 -k root_permission -val true` + `adb root`（adbd 直接 uid=0，无 su）。
- 网络拓扑：QEMU SLIRP，guest=10.0.2.15，**宿主机回环 = 10.0.2.2**。
- hosts：直接写 `/system/etc/hosts`（需 system_disk_readonly=false；写普通文件**能跨重启持久**）。
  指向 10.0.2.2 的域名：gf-cn.cdn.sunborngame.com / gfcn-transit.gw(-ly).sunborngame.com /
  gfcn-transitheart-gw / gfcn-game.gw.merge / gf-report-data-jp-api。
- **CA 注入（核心成果）**：客户端 Java 栈严格校验 TLS。方案 = 改 conscrypt apex：
  - 解包 `/system/apex/com.android.conscrypt.apex`（zip，payload 在偏移 4096，STORED 无哈希树）
  - payload=ext4 带 `shared_blocks`（RO-only）→ `e2fsck -fy -E unshare_blocks` 解除
  - **文件系统已满（1983/1988 块）**：删 2 个公共 CA 腾块后写入 `c05d588b.0`（我们 CA 的
    subject_hash_old 名）；payload 尺寸保持 8,220,672 不变
  - **apex 总尺寸必须与原版一致（8,364,032）**，原位补丁 payload 字节 + 修两处 CRC
    （local header @14、central directory @cd+16）；python-zipfile 重打包（尺寸变了）会被
    apexd 拒绝导致开机卡死
  - 备份：`/data/local/tmp/conscrypt_orig.apex`；宿主 `gfserver/tools/apex_work/`

### 2. ⚠️ MuMu 运维陷阱（重要）
- `control restart` / Android 内 `reboot` 有偶发卡死（starting_rom 永不完成）——**验证一律用
  冷循环：shutdown → launch**。
- 卡死救援：shutdown → **把 `vms/MuMuPlayer-15.0-0/system-diff.vdi` 挪走** → launch
  （= 系统盘回底包，hosts/apex 修改全丢，需重打）；坏 diff 存为 .broken1/.broken2 可删。
- `system_disk_readonly=true` 启动 = 干净系统盘（另一种救援法）。

### 3. 本地服务端（gfserver/server/gfserver.py）
- 127.0.0.1:80(http)+443(https 自签)，SLIRP NAT 到 guest。全请求落盘 logs/requests.log。
- 路由：/image/*（CDN 缓存白名单）、newserverList（POST body 形式！）、/passport/*、
  /index.php/*（网关，Index/versionreq 已备）。
- CDN 缓存：ImageConfig.txt（343B，热更背景开关表）+ background20220825.png（6MB，从设备
  files/Android/New/ 拉的原字节）。注意 /cartoon/*.jpg 会 404（登录页漫画，后续补）。

### 4. newserverList 协议（反汇编实证，全部拿到）
**响应是 XML（不是 JSON）**。客户端 `<GetServerListHandle>d__19::MoveNext` 用
XmlDocument + SelectSingleNode 解析：
- DocumentElement 子节点：**前 count-1 个 = 服务器条目，最后一个 = 版本闸门/公告节点**。
- 服务器条目 tag（=字段名）：worldId, addr, name（字面量被反作弊加密，经进程内存解密 metadata
  确认就是 'name'）, recommended(Convert.ToBoolean), condition(ToInt32；**注意 tag 是
  condition 不是字段的 conditon**), passport_addr, paycenter_addr, dcenter_addr, report_addr,
  transit_addr, ab_version, is_check(=InnerText=="1"), naive_switch(TryParse)。
  其中 worldId/addr/name/recommended/condition/passport_addr/paycenter_addr/dcenter_addr/
  report_addr/transit_addr/ab_version **缺失即抛 NullReference**（bl 0x1d37280）；
  is_check/naive_switch 缺失可容忍。
- **最后一个节点**：client_version（**缺失抛 NullReference！**）、top_client_version、
  version_desc、platform、notice_url、update_start_time、update_end_time（其余可容忍）。
- **版本闸门**：`ToInt32(ServerInfo静态.clientVersion) >= ToInt32(最后节点client_version)` 才放行，
  否则走"更新提示"分支（CommonLongTextConfirmBoxController）。
- 之后：`loadedLevelName=="HotUpdate"` → `listServer.Count>=2 → ServerSelectionController.show`
  （服务器选择列表）；否则 `listServer[0]` → `InitServerAndEnterGame`（Count=0 时越界异常）。
- 解析后客户端会触发 `ResCenter.LoadScene("HotUpdate")`（日志"跳转场景HotUpdate"）并**再发一次
  newserverList** + 刷新 ImageConfig。

### 5. 逆向工具（本次新建/修复）
- `gfserver/tools/dis_mem.py`：**反汇编进程内存里的解密方法体**（部分方法体磁盘上加密，
  文件版反汇编到 0x37ff000 断掉；内存版从 `/proc/pid/mem` dump，第一 LOAD 段文件偏移==vaddr，
  进程基址从 maps 的 libil2cpp r--p 行取）。BL 目标用 symmap 反查。
- `gfserver/tools/meta_mem2.bin`：**进程内存里的解密 global-metadata**（31MB，
  `/dev/zero (deleted)` 匿名映射，尺寸≈30,999,064；布局与磁盘 metadata.final.dat 同构，
  字符串区同偏移，但字面量表是解密真值——masked 字面量靠它读）。
- `gfserver/tools/so_tail_mem.bin`：libil2cpp 0x37f8000..0x3820000 内存窗口（解密态）。
- 修复了 dis_tool.py/meth.py/gfmeta.py 里归档搬迁后的旧路径（gfport 前缀）。

## 当前卡点（下一步从这里打）
解析后 ~3s 弹"获取服务器列表失败"框（GetLang(36069)+www.error/text，catch-all 吞掉异常类型，
**logcat 无 .NET 异常日志**）。已排除：缺标签（全给了）、版本闸门（client_version=0 恒过）、
listServer 空（2 servers 依旧）。弹框出现在**第二次 newserverList（场景切换后）之后**。
候选方向：
1. 二次请求的处理路径差异（usedServer/currentWorldId 状态影响分支？metadata 里有
   "usedServer：currentWorldId：" 字符串）。
2. levelName=="HotUpdate" 分支里 0x5969354(get_Count)/0x59693f4(get_Item) 之外的隐藏 throw
   （0x37ff000-0x37fff54 的解密区还有未逐行读的部分，特别是 0x37ff218 错误路径与 0x37ffb98..）。
3. `bl 0x5969758`（List.Add 泛型实例）的第三参（kind6 usage）语义。
4. 上真值对照：QA 端点字符串 `gf1-local-game-qa.sunborngame.com/server/transit/web/index.php`，
   或找 hoxy（github kyoukaya/hoxy）等老 GFL 代理项目里的 serverlist 样本。

## 运行手册（当前可用命令）
```
# 服务端（宿主）
cd D:\claude\gf\gfserver\server && python gfserver.py        # 127.0.0.1:80/443
# 设备（MuMu adb: E:\Program Files\Netease\MuMu\nx_main\adb.exe -s 127.0.0.1:16384）
adb root
# 客户端
adb shell "am force-stop com.sunborn.girlsfrontline.cn; monkey -p com.sunborn.girlsfrontline.cn -c android.intent.category.LAUNCHER 1"
# 日志
adb shell "logcat -d -s Unity:*"
```
带 MSYS 的 adb 命令记得 `export MSYS2_ARG_CONV_EXCL="*"`（防 /data 路径被改写）。
大数偏移用宿主 python 算（设备 sh 算术会截断）。

## 交付物口径（用户已确认）
原版 APK（不改包）+ 本地移植 + 设备配置脚本 = 最终交付；APK 在 gfserver/client/。
