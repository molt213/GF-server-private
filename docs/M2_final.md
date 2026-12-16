# M2 终版报告 —— 登录闭环 → 主界面（2026-10-01）

## 结论：**M2 完成并超出验收** ✅

验收口径（原定）：客户端从 Login 场景走到主界面；且**内容可改**——改服务端玩家数据、
重登后主界面数值跟着变。

实际达成：原版客户端在 MuMu 上**登录进主界面**（Home 场景），顶栏指挥官名/四项资源/
钻石全部来自我方 `server/content/player/l1.json`；把该文件里的名字与钻石改掉、重启客户端
重登，主界面显示随之改变（前后截图 `_m2_43_run.png` / `_m2_44_modded.png`）。
整条链 127.0.0.1（guest 10.0.2.2），**原版 APK 未改包**。

---

## 一、本轮打通的链路（全部实弹验证）

```
启动 → newserverList → 热更(0下载) → 游戏开始门
  → SDK 协议页(cnUserAgreement) → SDK 登录框(cnLogin) → [自动登录 cnTokenRf]
  → 队列换凭据 Index/getUidEnMicaQueue  ← 关键未知，本轮破解
  → Index/index（outdatacode 信封包 L1 JSON）  ← 主数据
  → 首屏并发：Friend/dormInfo、Manual/ReadList、Index/downloadSuccess、
              Index/crashLog、c=game&a=bannerAndSpot、心跳 heartBeatPacket
  → Home 主界面
```

## 二、本轮解决的 6 个卡点（按发现顺序）

### 1. SDK 协议页：条目必须是**合法 URI**（M1 的格式是错的）
`UserAgreementService.HandleUserAgreementResult` 对每个条目调
`UserAgreementModel.setUrl(entry)`，里面直接 `new URI(entry)`。
M1 用的 `hash#false#url#标题` 在第二个 `#` 处抛 `URISyntaxException`
→ `valid=false` → 协议页空转、登录活动随即自行关闭（表现为"点了游戏开始什么都没发生"）。
**正确做法**：`user_protocol` 直接给一个纯 URL（`http://10.0.2.2/passport/agreement`）。
协议页要**下拉到底**才能勾选，勾选后点"我同意"→ SDK 写 `files/User_Agreement`，
之后不再弹。

### 2. SDK 账号登录：`/passport/cnLogin`（JSON 体）+ `/passport/cnTokenRf`（长令牌自动登录）
- 请求：`{"passwd":"md5(密码)","x":0,"type":0,"game_channel_id":"cn_mica",
  "channel_id":"GWGW","account":"<邮箱或手机>"}`（本地会先校验邮箱/手机格式）。
- 响应由 Gson 按**字段名**映射到 `UserLoginBaseResultBean`：
  `open_id/token/long_token/is_guest/is_real/is_adult/age/digital_bind/...`。
  **`is_guest`/`is_real` 会被 `Integer.parseInt`** —— 缺字段直接崩
  （`cnTokenRf` 曾在 `UserModelService.HandlerUserLoginResultBean:132` 崩过）。
  没有 `errorReport` 字段即判定成功。
- 第二次登录走 `cnTokenRf`（`{"long_token":...}`），**响应格式必须与 cnLogin 完全一致**。

### 3. ★队列协议 `Index/getUidEnMicaQueue`（本轮的硬骨头，已定案）
方法体被反作弊按方法加密（磁盘上是密文），**从运行中的进程 `/proc/<pid>/mem` 里
dump 出解密后的 `SDKAdapter::RequestGetUIDWithToken(Handle)` 反汇编**才拿到：

- 请求：**明文表单**（无信封）
  `POST /index.php/1000/Index/getUidEnMicaQueue`
  `openid=<open_id>&sid=<token>&req_id=<unix><5位序号>`
- 响应：`"#" + base64(AuthCode 信封)`，**固定密钥 `yundoudou`**（登录前还没有会话 sign，
  与 M3 当年"登录前响应跨会话共享 12 字节 → 固定密钥"的观测吻合）；
  载荷是 **gzip 的 JSON**：`{"uid":"...","sign":"<32hex>","is_username_exist":true}`
- `is_username_exist=false` 会让客户端走**起名流程**（"请输入您的姓名"）；老号必须给 true。
- 客户端解出后写 `ConnectionController.statics+0x30(uid)/+0x28(sign)`，日志打"登陆成功"。

### 4. 静态表包 `stc_<data_version><md5(data_version)>.zip` 与 5209 表 schema 漂移
- 客户端按 `data_version` 拼 CDN 名（md5 就是 `md5(data_version)`，实测吻合），
  404 就弹"网络连接失败，是否重试？CacheData"。
  **做法**：把 M5 时代下载的真实包 `gfport/port/out/stc/stc_package.zip` 直接回给这个路径。
- 包里 **5209.stc 是 PC 继承版的 10 列 schema**（3 int + 7 string），而手机客户端
  `Cmd.StcDaily_pass::_UnPack` 只读 **9 个值**（int,int,str×6,int）→ 解析越界
  `Index was outside the bounds of the array` → `stcDaily_passList解析失败` → 整个读表失败。
  **做法**：重建 5209.stc 为**空表**（10 字节，格式照包内已有的 5122.stc）后重新打包。

### 5. L1 主数据：缺 `friend_with_user_info` 导致解析崩溃
`GameData::ReadUserInfo` 里 `j["friend_with_user_info"]` **没有 Contains 保护**，
LitJson 取不到键会返回"未初始化"的 JsonData，`arr.Count` 立刻抛
`The JsonData instance has to be initialized first` → 弹"账号数据异常,解析失败"。
**做法**：L1 JSON 补 `"friend_with_user_info": []`。
（顺带把 `ReadUserInfo` 的 297 个字面量全量提出来，作为"手机端期望的 L1 schema"清单。）

### 6. 会话 sign 必须**跨重启稳定**
服务端重启后内存会话表丢了 → `Index/index` 回 `error:0|票据错误`。
**做法**：`sign = sha256("gfserver:" + openid)[:32]` 确定性派生（不落盘、不用 MD5）。

## 三、服务端现状（`server/gfserver.py` + `server/gfcrypto.py`）

| 路由 | 行为 |
|---|---|
| `/passport/cnUserAgreement` | 回一条纯 URL 协议条目（本地 HTML 页） |
| `/passport/cnLogin`、`cnTokenRf` | 回完整登录 bean（open_id/token/long_token/…） |
| `/passport/cnGetConfigs` | 空成功（客户端"no notice"继续） |
| `/index.php/1000Index/version` | 版本闸门 JSON（data_version 固定 `f663fa6a…`） |
| `/index.php/1000Index/getUidEnMicaQueue` | 签发 uid+sign，回 `#`+yundoudou 信封 |
| `/index.php/1000Index/index` | 用会话 sign 解 outdatacode → 回 `#`+信封包 L1 JSON |
| `/data/stc_*.zip` | 回重建后的 STC 包 |
| 其它业务接口（dormInfo/ReadList/downloadSuccess/crashLog…） | 解信封→记日志→回空对象信封 |
| `c=game&a=bannerAndSpot`、`a=heartBeatPacket` | 空成功 |
| `content/player/l1.json` | **玩家数据（改文件即改游戏，按 mtime 热加载）** |

信封实现 `server/gfcrypto.py`：`#` 前缀、RC4+base64、26 字节前缀（exp10+sign16）、
载荷 gzip 自动识别；`encode_bytes` 支持 bytes 载荷（响应体是 gzip JSON）。

## 四、验收证据

- 主界面（改名前）：`docs/_m2_43_run.png` —— 指挥官 / 钻石 1660 / 资源 306588…
- 改名+改钻石后重登：`docs/_m2_44_modded.png` —— **指挥官M2 / 钻石 8888**（其余不变）
- 复现：`docs/_m2_45_final.png`
- 全量请求日志：`server/logs/requests.log`

## 五、已知缺口（M3/M4 继续）

1. **业务接口目前回空对象**：宿舍/后勤/编成/商城等面板能打开但无数据（需按 STC 表逐个实现）。
2. **L3 资源层**：热更清单是空的，主界面缺部分立绘/横幅（`Pics/Guns/*_big` 等），
   日志里成片"资源不存在"——需要把资源包清单填上（M5 路线的 PC 资源重打包）。
3. **等级显示**：`user_info.lv` 改动后顶栏等级仍显示 152（另有来源或缓存），待查。
4. `Index/crashLog` 客户端仍在报资源缺失（属第 2 条），本地移植已回 200 不再阻塞。

## 六、设备/运维（不变）

- 服务端**单实例**（启动前确认 0 监听）；MuMu 走 hosts → 10.0.2.2；apex CA 注入照 M1。
- 工具链补充：`/proc/<pid>/mem` 按 4096 对齐 dump（设备 shell 是 32 位算术，
  64 位地址要在宿主算好十进制再传 `dd skip=`）。
