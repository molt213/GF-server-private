# GF 本地私服 —— 交付说明（gfserver-release）

> 仅限本机研究用途：整条链不出网（服务端只绑 127.0.0.1，模拟器经 10.0.2.2 走本机回环）。
> 不分发改包、不公开服务端；**原版 APK 不修改**。

## 一、包里有什么

```
gfserver/
├── server/                 服务端（Python 标准库，无第三方依赖）
│   ├── gfserver.py         HTTP/HTTPS 网关 + 路由 + 信封编解码
│   ├── handlers.py         业务端点（55 个 handler）
│   ├── state.py            L1 玩家数据原子改写
│   ├── gfcrypto.py         outdatacode 信封（Discuz authcode 变体）
│   ├── certs/              自签证书（游戏 Java 栈信任用，见 setup_device.bat）
│   ├── content/player/     玩家数据：l1.json / mail.json / products.json（改文件即改游戏）
│   ├── data/stc/           52 张静态表（掉落/后勤/建造/签到档期…）
│   └── data/cdn/           热更资源：ResConfigLocal*（清单）+ android3060/（5,840 个 .ab，6.9GB）
├── start_server.bat        一键起服（默认全清单口径）
├── stop_server.bat         一键停服
├── setup_device.bat        MuMu 设备侧准备（装 CA 到系统信任库）
└── RELEASE.md              本文件
```

## 二、快速开始（干净 MuMu 实例）

1. **起服**：双击 `start_server.bat`，看到 `已就绪：http://127.0.0.1` 即可。
2. **设备准备**：模拟器启动后双击 `setup_device.bat`（装 CA 到系统信任库）。
3. **装 APK**：原版 `3055538_..._GWGW.shell.signed.apk` 直接 `adb install`（不改包）。
4. **进游戏**：登录 → 首次会弹"检测到有资源文件需要更新（约 5.6GB）"→ 确认 →
   从本机下载（模拟器内是 10.0.2.2，全程本机回环）→ 下载完自动进登录屏。
   之后**永久秒进**（缓存落 `Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/`）。
5. 想跳过下载（资源是 APK 内置旧版）：把 `start_server.bat` 里
   `GF_MANIFEST=ResConfigLocal.fulltrimmed.bak` 改成 `ResConfigLocal.cleared.bak`。

## 三、已实测的闭环（2026-10-02）

| 线 | 结果 |
|---|---|
| 登录链 | Index/version → getUidEnMicaQueue → Index/index → attendance/home/balance 全通，无弹窗 |
| 资源 | 全清单首启下载 5.6GB → 缓存持久化 → 断点续传 → 二次启动零下载；登录背景/主界面立绘换成 3.0600 新资源 |
| 后勤 | 发起/结算/中止，产出=STC 表 × 等级加成 × 批次（精确） |
| 建造 | 人形制造（5005 真随机出货 + 倒计时）、立即完成、装备制造三端点（开工/立即完成/领取全部）全通，重登保持 |
| 技能训练 | 研发-技能训练 `Gun/skillUpgrade`：技能等级 +1、训练位落 `squad_skill_slot` |
| 邮件/签到 | 邮件面板不再崩（`mail_list` 口径修正）；签到面板空结构安全 |

## 四、运维要点

- **单实例**：起服后确认 `netstat -ano | findstr ":80 "` 只有一行 LISTENING；
  多个实例会抢请求（SO_REUSEADDR），表现为"改了代码没生效"。
- **日志**：`server/logs/requests.log`（全部请求/响应摘要）、`server/logs/crashlog.txt`
  （客户端上传的崩溃上下文）。排障更快的通道：`adb shell logcat -s Unity:V`（客户端完整请求+回包）。
- **改内容**：`content/player/l1.json`（数值都是字符串）、`mail.json`、`products.json`
  都是 mtime 热加载，改完即生效（不用重启）。
- **清单切换**：环境变量 `GF_MANIFEST`（data/cdn 下的文件名）。

## 五、边界与限制（如实记录）

- 战斗（主线/旁支）尚未打通：Phase B 进行中。
- 部分面板数据仍为空壳（签到奖励格、活动、任务），但**不崩、不卡登录**。
- 真机（非 root）无法把自签 CA 装进系统信任库 → 只能在 root 模拟器/root 真机上跑。
- 版本闸门固定 `client_version=30600`（对应本 APK）。
