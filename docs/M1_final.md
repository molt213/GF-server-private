# M1 终版报告 —— 原版客户端 + 本地移植打通（2026-10-01）

## 结论：**M1 完成并超出验收** ✅

验收口径（原定）：客户端过版本闸门 + 服务器列表，停在 SDK 登录页且能提交。
实际达成：客户端走完 **启动 → CDN 配置 → newserverList(XML) → 热更检查(0 下载) →
游戏开始门 → SDK 协议/登录活动 → 游戏 Login 场景 → Index/version（打到本地网关）**
——全链 127.0.0.1（guest 侧 10.0.2.2），**原版 APK 未改包**。

---

## 一、本轮解决的关键卡点（按发现顺序）

### 1. newserverList 解析后的"获取服务器列表失败"框 —— `recommended` 必须是整数
`<GetServerListHandle>d__19::MoveNext` 用 `Convert.ToBoolean(Convert.ToInt32(text))`
解析 `recommended`。此前发 `<recommended>True</recommended>` → `ToInt32("True")` 抛
FormatException → catch-all 弹框（框里显示 www.text = 我们的 XML）。**改发 "1" 即过。**
（同时确认 gate 节点 4 个必填 tag：notice_url / update_start_time / update_end_time /
client_version，缺失即 NullReference。）

### 2. 热更配置表 = OSS 上的 UnityFS bundle（AssetBundleDataObject）
- 客户端在 HotUpdate 场景拉 `https://gf-cn.oss-cn-beijing.aliyuncs.com/<哈希名>.txt`
  （哈希名随 ab_version 变化）→ 解析出 5 张下载清单（Base 3443 / Add 2472 / bytes 1063 /
  JP 0 / CN 0），本地为空 → 要下 10.2GB → 弹更新框（取消=退出）。
- **做法：自建空清单配置**。用 UnityPy 解出 MonoBehaviour("ResData", class
  AssetBundleDataObject, 44 字段) 的 15.4MB 序列化数据，逐字段对齐解析（关键：Hash128 与
  私有 filePath/XLua 字段不序列化；bool=1字节+对齐4；List=count+items），
  然后 **把 5 张清单 count 全部清零 + 尺寸/数量标量清零**，其余（resUrl/daBaoTime/tips/
  prefabVision 34 条）原样保留 → UnityPy 重打包（8KB）→ 服务器对该域任意 .txt 回它。
  客户端判定"无需下载" → 直接进游戏开始门。
- 解析器/重建器：`tools/parse_resdata.py`、`tools/scan_resdata_tail.py`（会话内联脚本完成
  了 splice+repack）；产物 `server/data/cdn/ResConfigLocal`。

### 3. TLS：Java 栈信任问题（核心障碍，跨多轮）
现象：`javax.net.ssl.SSLHandshakeException: Trust anchor for certification path not found`
（浏览器同 ERR_CERT_AUTHORITY_INVALID），而 Settings 的"可信凭据"里能看到我们的 CA。
**最终解释（三层）**：
- **僵尸服务器陷阱**：反复 `taskkill` 后端口被多个 python 进程轮流持有，新旧证书随机
  上线 —— 排查时"一会儿信任一会儿不信任"全因此。**运维规则：先确认 0 个监听再启动，
  永远单实例。**
- **信任的证书形态**：设备信任的 anchor = 最初那把自签名证书（apex c05d588b.0）。
  实测：服务器直接拿 **同一 subject+同一密钥的自签名证书**（=anchor 本身或同 key 变体）
  时，Java 栈验证通过；中间换过 CA 签发的 leaf 链反而失败。最终做法：**重签自签名证书**
  （同 CN/O、同 server.orig.key、825 天）+ **SAN 补全**（含 OSS 域、report-data-cn 等
  全部要拦截的域）→ 信任 ✓ 主机名 ✓。
- **/system/etc/security/cacerts 的老路径也有我们的文件**（同 apex 一致），双保险。
- 证书材料：`server/certs/gf_full.crt`（现役）、`server.orig.key`（anchor 私钥）、
  `gf_ca.pem`（anchor 原件）。**不要再用 leaf 链**。

### 4. SDK 协议：`/passport/cnUserAgreement`（两条崩溃）
- 响应缺 `user_protocol` → `UserAgreementService.HandleUserAgreementResult` 对 null
  做 `split(",")` → NPE 崩溃（OkHttp 线程 → 进程死）。
- 给空串 → 构造出无效条目 → 协议页 WebView 打开空 URL →
  `IllegalArgumentException: Expected URL scheme` 崩溃。
- **正确格式**（反编译 smali 实证）：`user_protocol` = 逗号分隔，条目 =
  `hashcode#isConfirm#url#标题`（split("#") 长度 > 3 才有效）。
  本地移植给一条指向本地的条目（`http://10.0.2.2/passport/agreement`），服务器同时提供该
  HTML 页。SDK 登录活动（UserCenterLoginActivity）随后正常启动（本机因已有缓存账号
  自动返回），游戏进入 Login 场景。

---

## 二、完整请求序列（本地服务端实收，全部 127.0.0.1）

| # | 请求 | 通道 | 响应 |
|---|---|---|---|
| 1 | GET /image/ImageConfig.txt（Boot） | CDN :80 | 343B 缓存 |
| 2 | POST /index.php c=game&a=newserverList（103B 表单） | transit :443 TLS | XML 2 servers+gate |
| 3 | GET /image/ImageConfig.txt?r=（HotUpdate） | CDN :80 | 343B |
| 4 | GET /xWpK2j2…txt（OSS 配置表） | OSS :443 TLS | 8KB 空清单 bundle |
| 5 | POST /index.php c=game&a=newserverList（HotUpdate, TLS） | transit :443 TLS | XML |
| 6 | POST /passport/cnUserAgreement（JSON 体） | passport :80 | user_protocol 1 条 |
| 7 | POST /index.php/1000Index/version（`=&req_id=…`） | 网关 :80 | 版本 JSON |
| 8 | （同上，SDK 登录活动返回后再来一轮 6→7） | | |

日志：`server/logs/requests.log`（含端口/TLS 标记）。

## 三、当前设备状态（MuMu NX / Android 15）

- hosts：sunborngame 全系 + OSS + report-data-cn → 10.0.2.2（`/system/etc/hosts`）。
- 信任：apex cacerts `c05d588b.0`（=gf_ca.pem）+ 老路径 `/system/etc/security/cacerts/
  c05d588b.0`；`/apex` 挂载为 loop4 RO（payload 已是修改版，mod4 尺寸保持法）。
- 服务端：`gfserver/server/gfserver.py` 单实例（**启动前确认 0 监听**）。

## 四、下一步（M2 入口已就位）

客户端在 Login 场景等 `Index/version` 之后的队列协议：`getUidEnMicaQueue`（sign 签发）
→ `Index/index`（authcode 信封包 L1 JSON）→ 首屏并发接口。反汇编工具链
（`tools/dis_ann.py` 全注释版、symmap、meta_mem2.bin）与协议知识（M4 的 authcode/
outdatacode）可直接接上。
