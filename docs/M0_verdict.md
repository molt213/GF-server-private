# M0 走通判定报告 —— 2026-09-30

## 结论：**GO** ✅（原安卓客户端在 MuMu 上完整跑起，反作弊未拦截，进入本地移植 M1）

---

## M0.1 APK 验明 ✅

- 原始包：`client\3055538_20240920155113_gw_v3.0600_506_GWGW.shell.signed.apk`（307,600,380 B，
  12,707 项）。文件名里的 `.shell` **不是加密壳**：classes.dex 明文（9,563,216 B），与解包树一致。
- **与解包树 `apk_cn\` 逐字节同源**：libil2cpp.so / libtersafe2.so / global-metadata.dat
  SHA-256 全部 MATCH → gfport 的 M1 metadata 分析对本包完全适用。
- 签名：**v1 + v2 scheme 均通过验证**，官方 RSA-2048 证书（CN=cn）原装。
- 反作弊加载链（manifest + so 实证）：腾讯 TP2（libtersafe2.so 6.7MB + libtprt.so）+ ACE
  （`com.ace.gshell.GP6Service` exported 独立进程）+ assets 成套签名文件（`__tpinfo.*`）。

## M0.2 客户端可跑性 ✅（超出预期）

- MuMu NX（Android 15 引擎，`abilist = x86_64, arm64-v8a, x86` —— **arm64 转译可用**，
  原侦察"只有 armv7"的担心解除）安装原始 APK：`Success: streamed 307600380 bytes`。
- 启动 → **GameActivity 前台、进程存活（RSS 766MB，il2cpp 已加载）**，完整渲染启动屏：
  雪景插画、服务器板（M4A1/推荐/变更）、资源校验/清除缓存、点击屏幕开始、进度条。
- **TP2/GP6Service 全程零拦截、零崩溃、零日志**——签名校验通过（原签名），行为安静。
- 截图：`docs\_m0_screen1.png`。

## M0.3 启动请求序列（部分完成，剩余滚入 M1）

客户端自己把请求打进了 Unity logcat，目前观测到的前两步：

| # | 请求 | 结果 |
|---|---|---|
| 1 | `GET http://gf-cn.cdn.sunborngame.com/image/ImageConfig.txt` | 打的是**真实 CDN**，成功（配置引导步） |
| 2 | `GET https://gfcn-transit.gw.sunborngame.com/index.php?c=game&a=newserverList&channel=cn_mica&device=adr&platformChannelId=GWGW&check_version=30600&rnd=<随机>` | **UnknownHostException**（transit 域名已不可解析）→ 弹"获取服务器列表失败"可重试对话框 |

后续步骤（登录页 → passport → 版本闸门 → Index/*）需要把 transit 指到本地服务端后才会继续
——这就是 M1 补丁器的活：本地 DNS/代理重定向 + 明文捕获。logcat 里客户端自报 URL 这一点
意味着**请求序列的观测成本比预想低**（不用全靠 mitmproxy）。

## M0.4 反作弊无后端行为 ✅（初判）

当前状态即"后端不存在"（transit DNS 失败）：客户端**优雅弹窗、可重试、不闪退、不强杀进程**；
TP2 无任何拦截动作。更长的断网/假网压测滚入 M3（长稳观察）。

## 额外发现

- **启动屏雪景插画就在 APK 本地资源里**（渲染即证据，非热更下载）→ 归档的 GFPort 缺的那张
  图可以从 `apk_cn` 的 bundle 里抽出来补上（顺手的收获）。
- 客户端会连真实 CDN 拿 ImageConfig —— 本地移植阶段应把 CDN 域名一并重定向，做到整链不出网。

## 下一步（M1）

本地 Python 服务端（versionreq / newserverList / passport 假登录）+ 域名重定向
（http_proxy 或 DNS）→ 客户端过了服务器列表、停在 SDK 登录页。请求序列的完整采集在 M1 顺带完成。
