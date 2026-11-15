# 内嵌 CA 实验记录（CA_EMBEDDED_TEST）

> 日期：2026-11-07
> 对象：`com.sunborn.girlsfrontline.cn` versionCode 506（gf_cn_506）+ 本地 gfserver（python3.14，pid 7349，8080/8443 双端口）
> 环境：Android 模拟器（Mumu，root）。三臂 + 独立复核共五轮运行；全程未碰真机。
> 文档依据：造包工位、三臂执行工位、独立复核工位、截图清理工位的回传记录（原样转写），加撰稿时本工位重跑的少量廉价核验（凡撰稿时自己跑过的都标了【撰稿时复核】）。

## 结论（三句）

1. **成。** 把 NSC（`res/xml/network_security_config.xml`）里 trust-anchors 的第二个 `<certificates>` 从字符串 `"user"` 二进制补丁为资源引用 `@0x7f01000c`、并把该资源文件内容换成 molt_ca PEM 之后，在 apex / system / 用户库三处信任库都不含 molt_ca 的干净环境下，客户端对 `gfcn-transit01.molt213.top:8443` 的 TLS 握手成功、`newserverList` 拿到 200——三库全空，信任只能来自 APK 内部。
2. **这个"成"不是包结构上的巧合，鉴别是专门做过的：** 另造了一个 NSC 字节逐位相同、subject 相同、只换密钥对的假 CA 包（shamca），同一环境下 8443 零成功（客户端 `Trust anchor for certification path not found` + 服务端 `CERTIFICATE_UNKNOWN` alert），同窗口 8080 明文照常 200——失败精确落在"证书不被信任"这一种，而不是"NSC 补丁把解析弄坏"（8080 通反证解析没坏）或"改包机制本身伪造成功"（假锚确实没被认）。若这条路不成立，归因就是"客户端不认包内锚点"；实验证明假锚不被认、真锚被认，两者被干净地区分开了。
3. **独立复核通过（verdict: `embedded-ca-works`）**：复核者本人在设备上亲手清空三处信任库（含客户端进程自身 mount ns 里无注入 CA）、重跑 rawca 与 shamca 两臂复现同一差分，包本体与字节级比对全部独立执行；据此成品包已复制为 `gfserver/repack/gf_cn_506_rawca.apk`（sha256 `2898492c405f993669b566a4f3bdd1106f91f60fe3a4a509f8d3e97163a19c7c`，318,403,335 B，见「成品包」节）。

## 实验设计

判定口径（各臂回传字段）：`tlsOk` = 判定窗口内服务端出现 `[local=8443 tls=True]` 的请求且拿到 `-> 200`；`httpOk` = 同窗口 8080 明文请求 `-> 200`；`storesClean` = 该臂启动客户端时 apex / system / 两处用户库都没有 molt_ca。

| 臂 | 安装的包 | NSC trust-anchors | 内嵌证书 | 预期 | 实测 |
|---|---|---|---|---|---|
| 1 真 CA | `.tmp/rawca/gf_cn_506_rawca.apk` | system + @0x7f01000c | 真 molt_ca | 8443 通 | tlsOk=true / httpOk=true / storesClean=true |
| 2 假 CA | `.tmp/rawca/gf_cn_506_shamca.apk` | system + @0x7f01000c（与臂 1 NSC 字节完全一致） | sham（同 subject 异密钥） | 8443 不通；若通 = 改包机制造假 | tlsOk=false / httpOk=true / storesClean=true |
| 3 还原+正对照 | `repack/gf_cn_506_userca_port.apk`（基线）+ 挂回 apex、恢复用户库 | system + "user"（基线原样，只读安装） | 无内嵌；molt_ca 回到 apex tmpfs + 两处用户库 | 8443 通（证明前两臂不是环境劣化的假象） | tlsOk=true / httpOk=true / storesClean=false（设计使然） |

`requests.log` 行数 / local8443 计数链条（服务端实时写，可回查）：臂 1 起点 12198 行（local8443=14）→ 臂 1 结束 12204（=15）→ 臂 2 结束 12208（=15，零新增成功）→ 臂 3 结束 12214（=16）；独立复核自跑 rawca → 12220（=17）、shamca → 12224（=17，零新增成功）、正对照 → 12230（=18）。

---

## 三臂命令与输出原文

### 臂 1：APK 内置真 CA（rawca）——tlsOk=true, httpOk=true, storesClean=true

**【1 换包与包验证】**

```
adb install -r -d D:/claude/gf/.tmp/rawca/gf_cn_506_rawca.apk
-> Performing Incremental Install
-> Success: streamed 318403335 bytes

pm path
-> /data/app/~~x5vDCOuPTClFW-jScFJxAg==/com.sunborn.girlsfrontline.cn-Au97b5JUWJ00_QTBI6vxLQ==/base.apk
设备端 md5sum = 9a9a790941078260becf49710b158b12（与本地 md5sum 完全一致）；versionCode=506
```

NSC 验证（aapt2 dump xmltree --file res/xml/network_security_config.xml，SDK 34.0.0）：base-config cleartextTrafficPermitted=true，trust-anchors 下 certificates src="system" + certificates src=@0x7f01000c，无 user。

内嵌资源验证：0x7f01000c 资源名仍叫 anim/aihelp_bottom_in，但 unzip -p 该 entry 内容为 "-----BEGIN CERTIFICATE-----" PEM（1592B，md5 `8b054dd5b2f9baa4d486ee4dc830e2e7`）；openssl 解出 subject=CN=gfcn-transit01.molt213.top, O=gfserver, C=CN（自签），md5 指纹 `26:42:6C:63:6B:6B:02:3B:B8:1A:0F:69:9E:6E:6C:28`，与设备 /data/local/tmp/cacerts-fix/89ef52f1.0（adb pull 后 openssl 同指纹）为同一张证书。换包后缓存复查 du -sh = 7.7G（换包前也是 7.7G，未丢）。

**【2 清信任库】**

- apex：枚举 /proc/*/mountinfo 持有 com.android.conscrypt/cacerts 的 ns 实际约 65 个（tmpfs 已沿 shared peer group 传播，远多于上次的 4 个）；逐个 nsumount 后实际成功 4 条（pid 1=init, 664=zygote64, 666=zygote32, 7213=com.molt.gfserver），复扫 holders=0——unmount 同样经传播清干净了全部 ns。
- 复查：`ls /apex/com.android.conscrypt/cacerts | wc -l` = 145，89ef52f1.0 = "No such file or directory"，/proc/self/mountinfo 无 cacerts 挂载行（grep_rc=1）。
- /system/etc/security/cacerts：145 张，89ef52f1.0 与 c05d588b.0 均 "No such file or directory"。
- 用户库：先 `cp -a` 备份两处 89ef52f1.0 到 /data/local/tmp/bak_rawca_arm/{user0,keychain}/（md5 均 `8b054dd5b2f9baa4d486ee4dc830e2e7`），再 rm 清空，ls -la 两目录仅剩 . 与 ..。

**【3 前提终验】**

```
设备端 grep -l -i -E 'gfserver|molt213' apex 与 system 全库 rc=1 无命中
拉回 290 张（145+145）用 openssl x509 逐张解析 subject：
  scanned=290, parse failures=none, gfserver/molt213 hits=NONE
两处用户库 ls -A 为空
```

**【4 负向自检】**

```
pidof python3.14 = 7349
netstat -ltn 有 127.0.0.1:8080 与 127.0.0.1:8443 LISTEN
/etc/hosts 与 iptables -t nat -S 的
"-A OUTPUT -d 127.0.0.1/32 -p tcp --dport 80 -j REDIRECT --to-ports 8080" 原样未动
```

**【5 判定窗口】**

log 基线 12198 行（local8443=14）。

```
am force-stop
logcat -c
am start -n com.sunborn.girlsfrontline.cn/com.sunborn.girlsfrontline.MainActivity
等 60 秒
```

requests.log 新增 6 行（总数 12204，local8443=15）：

```
GET cdn-gfcn.molt213.top http://cdn-gfcn.molt213.top/image/ImageConfig.txt?r=1794039587  body=0B [local=8080 tls=False]
-> 200 cdn ImageConfig.txt (343B)
[tls hello sni='gfcn-transit01.molt213.top']
POST gfcn-transit01.molt213.top http://gfcn-transit01.molt213.top/index.php  body=103B [local=8443 tls=True]
  body: c=game&a=newserverList&channel=cn_mica&device=adr&platformChannelId=GWGW&check_version=30600&rnd=307243
-> 200 newserverList (XML, 2 servers + gate node)
```

logcat 判定：`logcat -d` 全量 1233 行中 `grep -c -E 'SSLHandshakeException|Trust anchor|SSLException|CertificateException'` = 0（客户端 uid=10058/pid=32476 无任何 TLS 失败字样；唯一带 connectTls 栈的 W/System.err 来自 pid 1770 = com.mumu.acc，异常是 volley NoConnectionError: SocketException Connection reset，属模拟器自身服务，与客户端无关）。

截图（设备 /data/local/tmp/rawca_arm_shot.png 与本地副本，均 2,940,187 字节）显示游戏到「点击屏幕开始」选服界面（当前服务器 M4A1 推荐），看完即已删除，两侧均不存在。

**该臂判定与偏差（回传 notes 原文）**

> 判定：8443 与 8080 同窗口双双 200——按 ask 的口径这是「NSC 解析正常 + 内嵌 CA 被客户端信任」的真阳性，不是环境巧合：三处信任库在实验前后都验过无 molt_ca（apex 145 无 89ef52f1.0、system 145 无 89ef52f1.0/c05d588b.0、两用户库为空，290 张证书 subject 逐张 openssl 解析零命中），故 8443 的信任只能来自 APK 内部。
>
> 判不准/偏差处：1) apex tmpfs 持有者实际约 65 个 ns（比 ask 预期的 4 个多，是挂载经 shared peer group 传播的结果），nsumount 卸载也沿传播一次性清空（4 次卸载后 holders=0），结果等效但过程与描述不同；2) oss config 这类 8443 请求在本窗口未出现，8443 上只看到了 newserverList 200——判定依据（8443 有请求且 200）已满足，但「两类请求都过」没验全；3) 手写的 AXML 解析器输出有错位（已弃用），NSC 结论以 aapt2 dump xmltree 为准；4) NSC 字符串池里残留 'user' 字样（二进制补丁残留），aapt2 层面确认没有任何 user 证书条目，运行行为（用户库清空后 8443 仍 200）也反证 user 锚未参与；5) 客户端留在选服界面未再做后续操作，下一臂开始前需重新 force-stop；6) png 已按要求删除，logcat 原文留在 D:/claude/gf/.tmp/rawca_arm_logcat.txt、证书库副本在 D:/claude/gf/.tmp/rawca_arm_stores/（均为本轮取证物，非报告）。

取证物留存：`D:/claude/gf/.tmp/rawca_arm_logcat.txt`、`D:/claude/gf/.tmp/rawca_arm_stores/`、用户库备份 `/data/local/tmp/bak_rawca_arm/{user0,keychain}/`（设备侧）。

### 臂 2：APK 内置假 CA（shamca）——tlsOk=false, httpOk=true, storesClean=true

**【0 sham 包本体验证】**

本地 md5sum gf_cn_506_shamca.apk = `357fac1c3c6492223c120b6b850f26e0`。aapt2 dump xmltree（SDK 34.0.0）res/xml/network_security_config.xml：base-config cleartextTrafficPermitted=true，trust-anchors = certificates src="system" + certificates src=@0x7f01000c（与 rawca 包逐字相同，无 user）。内嵌资源 res/anim/aihelp_bottom_in.xml 实际内容 = sham_ca.pem（unzip -p 后 md5 `a6723dcd51e57b850ab33a55cee4f87b` 与本地 sham_ca.pem 一致），openssl 解出 subject=CN=gfcn-transit01.molt213.top, O=gfserver, C=CN（与真 molt_ca 同 subject），md5 指纹 `80:E3:34:BB:A4:83:B7:6F:1C:81:92:1D:B5:90:C9:68` ≠ 真 molt_ca 的 `26:42:6C:63:6B:6B:02:3B:B8:1A:0F:69:9E:6E:6C:28`——同主体不同密钥，正是特异性对照要的形态。

**【1 基线】**

requests.log 12204 行（= 上一臂结束值），local8443=15；三库换包前复查：apex 145 张 89ef52f1 ABSENT、tmpfs holders=0、system 145 张无 molt_ca、user0/keychain ls -A 均空。

**【2 换包】**

```
am force-stop
adb install -r -d D:/claude/gf/.tmp/rawca/gf_cn_506_shamca.apk
-> Success: streamed 318403335 bytes

pm path
-> /data/app/~~x5STOvYWHSLPfEqQdN2how==/com.sunborn.girlsfrontline.cn-7ZXQX57RFOCIaul5r4iAOQ==/base.apk
设备端 md5sum = 357fac1c3c6492223c120b6b850f26e0（与本地一致）
缓存复查 du -sh = 7.7G 未丢
```

**【3 运行窗口】**

```
logcat -c
am start -n com.sunborn.girlsfrontline.cn/com.sunborn.girlsfrontline.MainActivity
等 60 秒 + 复查 30 秒（共 90s）
```

requests.log 新增 4 行（12204 -> 12208，local8443 仍 15）：

```
GET cdn-gfcn.molt213.top http://cdn-gfcn.molt213.top/image/ImageConfig.txt?r=1794039945  body=0B [local=8080 tls=False]
-> 200 cdn ImageConfig.txt (343B)
[tls hello sni='gfcn-transit01.molt213.top']
!! accept aborted: SSLError(1, '[SSL: SSLV3_ALERT_CERTIFICATE_UNKNOWN] ssl/tls alert certificate unknown (_ssl.c:1085)')
```

窗口内 local=8443 tls=True 的成功行数 = 0（grep 计数）。

客户端 logcat（pid 33260，uid 10058）失败原文：

```
11-07 16:25:49.831 I/Unity: [Log]request serverlist data:
https://gfcn-transit01.molt213.top:8443/index.php?c=game&a=newserverList&channel=cn_mica&device=adr&platformChannelId=GWGW&check_version=30600&rnd=178193
11-07 16:25:49.855 E/Unity (33260): UnityWebRequest: errorCallback with error=javax.net.ssl.SSLHandshakeException: java.security.cert.CertPathValidatorException: Trust anchor for certification path not found. url=https://gfcn-transit01.molt213.top:8443/index.php
11-07 16:25:49.864 E/Unity (33260): javax.net.ssl.SSLHandshakeException: java.security.cert.CertPathValidatorException: Trust anchor for certification path not found.
```

服务端（pid 7213）同步出现 `!! accept aborted: SSLError(1, '[SSL: SSLV3_ALERT_CERTIFICATE_UNKNOWN] ...')`。

**【4 终检】**

运行 90 秒后三库仍然干净：apex 145 张 89ef52f1 ABSENT、holders=0、system 145 张无 molt_ca、user0/keychain ls -A 均空；pidof python3.14 = 7349 服务端全程存活。logcat 原文留存于 `D:/claude/gf/.tmp/shamca_arm_logcat.txt`（本轮未产生截图）。

**该臂判定与偏差（回传 notes 原文）**

> 判定：tlsOk=false——8443 在 90 秒窗口内零成功（无任何 '[local=8443 tls=True] ... -> 200' 新增行），且失败形态与上一轮「三库全空」基线完全一致：客户端 'Trust anchor for certification path not found' + 服务端 'CERTIFICATE_UNKNOWN' alert。httpOk=true——同一窗口 8080 明文 'ImageConfig.txt -> 200' 正常，说明 NSC 解析没坏（cleartextTrafficPermitted 在）、网络链路正常，失败具体就是「证书不被信任」，不是 NSC 问题；这正是 ask 要求区分的两种情形，结论为后者。
>
> 特异性结论：sham 包与 rawca 包唯一差异是内嵌证书的密钥对（subject/结构/NSC 全同），真 CA 通、假 CA 不通——任务一的 8443 200 确由「信任了包内那张真 CA」导致，不是改包机制本身的假象。
>
> 判不准/偏差处：1) sham CA 与服务端证书 subject 相同，我原以为失败会是 Signature check failed，实际客户端报的仍是 'Trust anchor for certification path not found'——按实记录原文，不推测 Conscrypt 内部原因；2) 两臂窗口里 8443 都只出现 newserverList 一类请求（本臂连服务都没到），oss config 未出现，「两类请求都验」仍不完整，但判定口径只需 8443 成功 200 与否；3) 本轮按 ask 步骤未截图（工作区无 png），游戏失败后客户端日志显示继续加载本地资源（未见崩溃），最终状态未截屏确认；4) 客户端留在运行状态，下一臂开始前需重新 force-stop。

### 臂 3：还原与正对照——tlsOk=true, httpOk=true, storesClean=false

**【预检基线】**

服务端 python3.14 pid=7349、8080/8443 双 LISTEN；requests.log 12208 行、local8443=15（=上一臂结束值）；当时装的是 shamca 包（md5 `357fac1c...`）。

**【1 重装基线包】**

```
am force-stop
adb install -r -d D:/claude/gf/gfserver/repack/gf_cn_506_userca_port.apk
-> Success: streamed 318405638 bytes

pm path
-> /data/app/~~lTvF-Ie3G8Xd_KeWidX01A==/com.sunborn.girlsfrontline.cn-6R_-xR94Z-eRtQoftqkVkQ==/base.apk
设备端 md5sum = d228a1609146c3de745f49be2e0a3460（与本地 md5sum 一致）；versionCode=506
基线包未被修改（只读安装）
```

基线包 NSC（aapt2 dump xmltree，只读）：base-config cleartextTrafficPermitted=true，trust-anchors = src="system" + src="user"。

**【2 挂回 apex + 恢复用户库】**

挂载前 holders=0，目标 pid 全部存活（1=init、2139=adbd/shell、664=zygote64、666=zygote32、7213=com.molt.gfserver、7349=python3.14）。逐次 nsmount 并枚举：挂 init(1) -> count=146，传播即覆盖 49 个 ns（含 shell，shell 视角 apex=146）；随后查目标行数发现 2139 已被传播覆盖（1 行）、而 664/666/7213/7349 仍为 0 行（不同传播组，这正是当初需分次挂的原因），故继续单独挂：zygote64(664) -> holders 50、zygote32(666) -> holders 51、gfserver(7213) -> holders 53 且 python(7349) 被传播覆盖（1 行）。所有目标 pid 的 mountinfo 中 cacerts 行数均为 1（无叠挂）。

复查：`ls /apex/com.android.conscrypt/cacerts | wc -l` = 146，89ef52f1.0 存在（1592B）。

用户库恢复：`cp -a /data/local/tmp/bak_rawca_arm/{user0,keychain}/. ` 回两处（备份为第一臂所做、cp -a 保留属主权限），ls -la 显示两处各有一张 89ef52f1.0（system:system 644 1592B，与实验前第一臂基线清单一致），md5sum 均 `8b054dd5b2f9baa4d486ee4dc830e2e7`。

**【3 正对照】**

```
am force-stop
logcat -c
am start -n com.sunborn.girlsfrontline.cn/com.sunborn.girlsfrontline.MainActivity
等 60 秒
```

requests.log 新增 6 行（12208 -> 12214，local8443 15 -> 16）：

```
GET cdn-gfcn.molt213.top ... ImageConfig.txt [local=8080 tls=False]
-> 200 cdn ImageConfig.txt (343B)
[tls hello sni='gfcn-transit01.molt213.top']
POST gfcn-transit01.molt213.top ... index.php body=103B [local=8443 tls=True]
  body: c=game&a=newserverList&...
-> 200 newserverList (XML, 2 servers + gate node)
```

logcat 全量 `grep -c -E 'SSLHandshakeException|Trust anchor|SSLException|CERTIFICATE_UNKNOWN'` = 0；客户端(pid 34850)请求行与 gfserver(7213) 的 '[local=8443 tls=True]' 服务行在同一 logcat 里对上。

**【4 终态核对】**

hosts 与实验前逐行一致（127.0.0.1: gf-cn.cdn.sunborngame.com、gfcn-transit01/oss-gfcn-beijing/cdn-gfcn.molt213.top；10.0.2.2 六条 transit/report 行）；iptables -t nat -S OUTPUT 含 `-A OUTPUT -d 127.0.0.1/32 -p tcp -m tcp --dport 80 -j REDIRECT --to-ports 8080`；python3.14 pid 仍为 7349（三轮实验全程未变），8080/8443 双 LISTEN；apex 146 含 89ef52f1.0（holders=55，含新启动客户端进程），system 145，user0/keychain 各 89ef52f1.0；缓存 du -sh = 7.7G（与实验前同值）；装机 md5 `d228a1609146c3de745f49be2e0a3460`（基线包）。工作区 png 检查：`find D:/claude/gf -name '*.png' -mmin -240` 无输出（本轮未截图、历史截图均已删），`.tmp` 下留有本轮 logcat 取证 `D:/claude/gf/.tmp/restore_arm_logcat.txt`（151367B）。

**该臂判定与偏差（回传 notes 原文）**

> 判定：正对照通过——还原后的环境里 8443 重新拿到 200（newserverList，local8443 15->16），同窗口 8080 明文 200，logcat 零 TLS 异常；证明前两臂的"真 CA 通、假 CA 不通"不是环境劣化造成的假象，三轮实验环境自洽。storesClean 字段按其定义（该臂启动时三处是否都没有 molt_ca）如实填 false：本臂的目的就是恢复 molt_ca（apex tmpfs 146 张 + 两处用户库各一张），启动客户端时三处都含 molt_ca，这是设计使然而非失误；/system 本身仍为 145 张无 molt_ca，molt_ca 只经 tmpfs 覆盖层和用户库存在，与实验前状态一致。
>
> 判不准/偏差处：1) 「四个 ns」的落实方式与描述略有出入——init 挂一次即传播覆盖 shell(adbd)，zygote64/zygote32/gfserver 需各自单独挂（propagation 组不同），gfserver 挂 7213 后 python(7349) 被传播覆盖；六个关键 pid 的 mountinfo 均恰为 1 行、无叠挂，预实验可观察到的实质状态（init/shell/zygote64/zygote32/gfserver 均持有 tmpfs）已复原；2) tmpfs holders 总数现在是 55，第一臂卸载前枚举约 65——差异来自两轮之间系统/应用进程生死更迭（含已退出的旧客户端进程），非配置差异，四类关键 ns 均在；3) 用户库两张 89ef52f1.0 恢复自第一臂的备份（/data/local/tmp/bak_rawca_arm/），属主/权限/内容与实验前清单一致，但严格说是「备份还原」而非原始 inode；4) 正对照窗口同样只出现 newserverList 一类 8443 请求，oss config 未出现，与前两臂一致；5) 本轮未截图（ask 未要求），工作区无任何 240 分钟内新建的 png（find 验证）。

---

## 独立复核（verdict: embedded-ca-works）

复核者未依赖转述：四/五个复核点全部独立执行，两条关键臂（rawca / shamca）都在设备上完整重跑复现。

1. **信任库清空成立。** 复核者本人用 nsumount 循环把 apex tmpfs 从 54 个 holders 卸到 0（输出 `round 0: holders=54 ... final holders: 0`，4 次卸载经传播清空，/proc/self/mountinfo grep conscrypt/cacerts 为空）；随后 apex=145 张且 89ef52f1.0 ABSENT、/system=145 张且 89ef52f1.0/c05d588b.0 均无、两处用户库 ls -A 为空、对全部 290 张证书 `grep -a -i 'gfserver|molt213'` rc=1 零命中。启动后客户端 pid 36889 的 `/proc/36889/mountinfo` 中 conscrypt/cacerts 行数=0——客户端自己的视图里也没有任何注入 CA。
2. **8443 的 200 确来自 TLS。** 服务端 requests.log 新增 `POST gfcn-transit01.molt213.top ... [local=8443 tls=True]` + `-> 200 newserverList`，body rnd=991808 为全新值；同一秒 logcat 里客户端 pid 36889 发出 `https://gfcn-transit01.molt213.top:8443/index.php?...rnd=991808`，服务端 pid 7213 对应打出 200 行，双端对上；同窗口 8080 行是另一条 `[local=8080 tls=False]` 的 ImageConfig GET。缓存命中不会在服务端留日志，rnd/r 均新鲜。
3. **假包失败确为"证书不被信任"而非 NSC 坏。** 重装 shamca（md5 `357fac1c...`）后同窗口：8080 明文 ImageConfig -> 200 正常（cleartextTrafficPermitted 在、NSC 解析没坏），8443 零成功（local8443 计数 17→17），服务端 `!! accept aborted: SSLError(1, SSLV3_ALERT_CERTIFICATE_UNKNOWN)`，客户端 pid 37174 logcat 原文 `SSLHandshakeException: ...CertPathValidatorException: Trust anchor for certification path not found`（rnd=180106）。TLS 已走到证书验证阶段才失败；两臂失败形态一致且与 8080 全通并存，排除"NSC 解析坏导致两臂都断"。logcat 原文留存 `D:/claude/gf/.tmp/review_judge/shamca_arm_logcat.txt`。
4. **包本体正确。** `python -I check_embedded_ca.py` 两包均 PASS（@0x7f01000c -> res/anim/aihelp_bottom_in.xml，1592B PEM）；aapt2 dump xmltree 两包 NSC 均为 cleartextTrafficPermitted=true + trust-anchors{src="system" + src=@0x7f01000c}，无 user 条目；aapt2 dump resources：0x7f01000c=anim/aihelp_bottom_in，仅 () 一套配置；字节级：rawca 载体==molt_ca.pem（md5 `8b054dd5...`，与设备 /data/local/tmp/cacerts-fix/89ef52f1.0 及用户库备份同值），shamca 载体==sham_ca.pem（`a6723dcd...`）；openssl 两证 subject 相同（CN=gfcn-transit01.molt213.top, O=gfserver, C=CN）而 md5 指纹不同（`26:42:6C:...` vs `80:E3:34:...`）。
5. **两包仅证书不同。** apk_diff.py（python -I）输出：两包各 12707 条目 testzip=None、名字集合差=[]、与基线名字集合相同、差异条目恰 4 条（GFREPACK.RSA/GFREPACK.SF/MANIFEST.MF/aihelp_bottom_in.xml，后者同 1592B 不同 CRC）、`NSC identical between two apks: True`（sha256 `cb66c82f...` 672B，== nsc_patched.bin）、`rawca carrier == molt_ca.pem: True`、`shamca carrier == sham_ca.pem: True`。

复核结论原文：在 NSC 字节相同、信任库同样干净的条件下，真 CA→8443 TLS 200、假 CA→Trust anchor 失败，差分闭环，信任只能来自 APK 内嵌的那张真 CA。

复核时设备恢复核验：基线包重装 md5 `d228a1609146c3de745f49be2e0a3460`；nsmount 挂 init(1)/zygote64(664)/zygote(666)/gfserver(7213) 均 count=146，五 pid mountinfo 各恰 1 行、holders=55、python(7349) 经传播覆盖；用户库 cp -a 还原后 md5 均 `8b054dd5...`；正对照窗口 requests.log 12224->12230、local8443 17->18（rnd=865475 -> 200 newserverList），logcat TLS 失败计数=0；hosts 含 3 条 molt213->127.0.0.1、iptables REDIRECT 在位、python3.14 pid=7349 全程未变、8080/8443 双 LISTEN；设备 /data/local/tmp、/sdcard 及工作区 D:/claude/gf 均无 120 分钟内 png。

复核遗留（回传 caveats 原文）：1) 记录中三臂当时的瞬时信任库状态无法回溯重观测——改为用自己的重跑直接证明同一命题；2) 所有 8443 判定窗口（复核两次与记录三次）都只出现 newserverList 一类请求，oss config 类 8443 请求从未在任何窗口出现——"8443 有 TLS 成功 200"的判定口径已满足，但"两类 8443 请求都过"始终未验；3) sham 臂客户端报的是 'Trust anchor for certification path not found' 而非签名校验失败字样，同主体异密钥下该形态与"引用根本没加载出锚"不可区分，但本判定不依赖区分——rawca 臂已证明引用机制能加载包内 PEM，sham 臂的作用是排除"改包机制本身伪造成功"；4) logcat TLS 失败 grep 覆盖全 buffer（含模拟器自身服务），计数为 0，无混杂项需剔除；5) 复核自跑臂在 60 秒窗口内即出现判定请求，客户端最终留在运行中的选服界面（正对照后未 force-stop）。

---

## 这个包到底怎么改的

### NSC 从什么变成什么

基线包 `gf_cn_506_userca_port.apk` 的 `res/xml/network_security_config.xml`（aapt2 dump xmltree 原文）：

```
E: network-security-config
  E: base-config
    A: cleartextTrafficPermitted=true (Raw: "true")
    E: trust-anchors
      E: certificates
        A: src="system" (Raw: "system")
      E: certificates
        A: src="user" (Raw: "user")
```

成品包（rawca / shamca 两包 NSC 字节完全一致，672 B 长度不变；nsc_patched.bin sha256 = `cb66c82f8fe29d98349efee4692dda6066fee6b34fdeaed5474ff115056ea926`【撰稿时复核】）：

```
E: certificates
  A: src="system" (Raw: "system")
E: certificates
  A: src=@0x7f01000c      （无 Raw —— 即"指向 APK 内资源 0x7f01000c"）
```

改动方式不是重编译，而是对 672 B 的编译后二进制 XML 做补丁：第二个 `<certificates>` 的 src 属性，dataType(+15) 由 0x03（STRING）改为 0x01（REFERENCE），data(+16) 由 0x8 改为 0x7f01000c，并把 rawValueIndex 清为 0xFFFFFFFF。补丁自检（自研解析器输出）：`before Attr(off=0x022c raw='user' dt=0x03 data=0x8)` -> `after Attr(raw_idx=0xffffffff dt=0x01 data=0x7f01000c)`；src="system"（off=0x01dc）与 cleartextTrafficPermitted（dt=0x12 data=0xffffffff）未动。补丁塞入 test.apk 副本后 aapt2 dump xmltree => `E: certificates / A: src="system" (Raw: "system") / E: certificates / A: src=@0x7f01000c`，与目标形态逐字一致。

**实际改了 9 字节，不是任务书说的 5 字节**：dataType(1) + data(4) 之外还把 rawValueIndex 清为 0xFFFFFFFF（4 B）。不清的话该属性仍带 raw 字符串 "user"，运行时经 getAttributeValue 读到的可能仍是旧字符串；清空后与 aapt2 34.0.0 对 src="@raw/x" 的实测编译输出逐字段一致——这是用 aapt2 compile+link 编最小 src="@raw/ca" 测试包后字节级核对的：REFERENCE 属性 dataType=0x01、rawValueIndex=0xffffffff、data=资源 id，dump xmltree 显示 `A: src=@0x7f010000`（无 Raw）。文件长度仍 672 B 不变。

遗留瑕疵：NSC 字符串池里残留 'user' 字样（二进制补丁不重写字符串池）。aapt2 层面确认没有任何 user 证书条目；运行行为（用户库清空后 8443 仍 200）也反证 user 锚未参与。

### 引用指向哪个资源、那个资源原来是什么

引用指向资源 **0x7f01000c = `res/anim/aihelp_bottom_in.xml`**：原是 AIHelp 客服 SDK 底部弹窗动画（原编译 XML 352 B）。造包时把该 zip 条目的**文件内容**整个替换为 PEM 字节（1592 B）；资源表条目、资源名、类型均未动。

### 为什么换它安全（造包工位实测依据）

- aapt2 dump resources 显示该 id 只有一套 () 配置：`resource 0x7f01000c anim/aihelp_bottom_in / () (file) res/anim/aihelp_bottom_in.xml type=XML`。
- 资源表内唯一引用者是 style/aihelp_dialog_from_bottom_anim (0x7f0f0166) 的 0x010100b4/0x010100b5（windowEnterAnimation/windowExitAnimation），只在 AIHelp 客服弹窗打开时加载。
- 不在 AndroidManifest 启动路径上，也不含 Weibo FileProvider 引用的 wbsdk_filepaths.xml 那种 attachInfo 即读形态。
- 登录流程不读取该资源。

已知牺牲：AIHelp 客服界面若被打开，其底部弹窗动画资源已是 PEM 字节，该界面动画会异常（预期内牺牲，登录主链路不涉及）。

### 造包流水（复现用）

脚本均在 `D:/claude/gf/.tmp/rawca/`：`build_embedded_ca.py`（造包）、`patch_nsc.py`（NSC 二进制补丁）、`make_sham_ca.sh` + `openssl_sham.cnf`（假 CA）、`check_embedded_ca.py`（任务方预置校验脚本，只运行未修改）。

1. 基线包 `gf_cn_506_userca_port.apk`（sha256 `5dc2b52564380d25ac6b41d5020ba355669f0872be6501c3735d76a6e17c5a64`，318,405,638 B【撰稿时复核】）造包前后哈希不变，未改动。
2. python-zipfile 流式重写：12707 条目逐条复制（STORED 405 / DEFLATED 12302），丢 3 个旧签名成员 META-INF/{MANIFEST.MF, GFREPACK.SF, GFREPACK.RSA}；NSC 换为补丁后的 nsc_patched.bin；`res/anim/aihelp_bottom_in.xml` 文件内容替换为 PEM。
3. `zipalign -p -f 4` 后用 gfrepack 密钥 apksigner 签名 v1+v2（无 v3）：`java -jar .../apksigner.jar sign --key gfrepack.pk8 --cert gfrepack.crt --v1 true --v2 true --v3 false`。
4. `apksigner verify --verbose` 两包均：Verifies / v1 true / v2 true / v3 false / v3.1 false / v4 false；`verify --print-certs` => Signer #1 certificate DN: CN=gfserver repack, SHA-256 `8d7b4c0c871a15125add47e3a8f31b143a2698fc6e71f214a1be782e40f16009`, SHA-1 `fde37f089760fec3235f6f900aaf6b086df2b791`（gfrepack）。
5. aapt2 dump badging 首行两包均为 `package: name='com.sunborn.girlsfrontline.cn' versionCode='506' versionName='3.0600_506'`。
6. 同构性交叉比对：两包各 12707 条目、名字集合相同；size+CRC 不同的条目恰 4 个：META-INF/GFREPACK.RSA、META-INF/GFREPACK.SF、META-INF/MANIFEST.MF（对不同内容的签名）与 res/anim/aihelp_bottom_in.xml（PEM 载体）；NSC 字节两包完全一致。zipfile.testzip() 两包均 OK（各 12707 条目全量 CRC 通过）。
7. 附带产物：apksigner 自动生成 `.idsig` 伴生文件（v4=false 的副产品），不影响安装。

### 假 CA 对照包（sham_ca.pem）

make_sham_ca.sh + openssl_sham.cnf 生成。openssl x509 -noout -text：subject/issuer=CN=gfcn-transit01.molt213.top, O=gfserver, C=CN；RSA 2048 sha256WithRSAEncryption；notBefore Nov 7 07:28:28 2026 → notAfter Nov 4 07:28:28 2036（跨度 3650 天，与 molt_ca 2026-11-06→2036-11-03 相同）；扩展集与 molt_ca 逐项一致：X509v3 Basic Constraints: critical CA:TRUE / Key Usage: critical Digital Signature, Key Encipherment, Certificate Sign / Extended Key Usage: TLS Web Server Authentication / Subject Key Identifier / SAN=DNS:gfcn-transit01.molt213.top, DNS:oss-gfcn-beijing.molt213.top, DNS:cdn-gfcn.molt213.top, DNS:*.molt213.top, DNS:molt213.top, DNS:gfcn-transit.gw.sunborngame.com, DNS:gf-cn.cdn.sunborngame.com, DNS:gf-cn.oss-cn-beijing.aliyuncs.com, IP Address:10.0.2.2, IP Address:127.0.0.1；无 AKI（molt_ca 也无）。openssl verify -CAfile sham_ca.pem sham_ca.pem => OK。公钥 sha256：molt `5d5290e7...` vs sham `a8905415...`（不同）；PEM sha256：molt `03b69587...` vs sham `c88c3ade...`；两者均 1592 B。sham 的 serial 与 SKI 与 molt_ca 不同——这是换密钥的必然结果；AKI 显式未加（openssl 3.x 默认给自签证书注入 AKI，需 openssl_sham.cnf 的显式 x509_extensions 段才能避免）。

### 任务书指定自检（check_embedded_ca.py，输出原文）

```
python -I D:/claude/gf/.tmp/rawca/check_embedded_ca.py D:/claude/gf/.tmp/rawca/gf_cn_506_rawca.apk D:/claude/gf/gfserver/dist-phone/certs/molt_ca.pem
-> D:/claude/gf/.tmp/rawca/gf_cn_506_rawca.apk: PASS
     . 引用 @0x7f01000c 的配置 () -> res/anim/aihelp_bottom_in.xml
     . 载有 PEM 的文件：res/anim/aihelp_bottom_in.xml（1592 B）

同命令对 shamca.apk + sham_ca.pem
-> ...: PASS（同样两条 note）
```

该脚本是任务方预置于 D:/claude/gf/.tmp/rawca/ 的，只运行未修改（撰稿时本工位重跑了一次，两包输出与上述完全一致【撰稿时复核】）。开发过程中的一个说明：最初想自写校验脚本，被 Mimosa hook 连续拦截后确认应使用预置脚本；patch_nsc.py 开发中修了三个解析 bug（start-element 属性区基址应为 off+16+0x14、顶层 RES_XML_TYPE 的 size 是整文件长、Res_value 的 dataType 在 +15 而非 +14），最终补丁经独立 aapt2 解析验证后才进入造包。

### 这个做法对出成品意味着什么

- **本实验的包是为验证机制而造的，不是成品形态。** 为了不动资源表结构（避免重排资源 id、避免 apktool 重编译引入的未知变量），复用了现有资源 0x7f01000c 当 PEM 载体，代价是牺牲了一个 SDK 动画资源（AIHelp 客服弹窗动画）。机制已经验证，这个复用**不该进正式包**。
- **出正式包的正确做法**：用 apktool（或等价工具）解码 → 新增一个真正的 `res/raw/` 条目（如 `res/raw/gf_molt_ca.pem`）→ NSC 写 `src="@raw/gf_molt_ca"` → 重编译重签。这样不牺牲任何现有资源，还能顺带消除 NSC 字符串池里的 "user" 残留，PEM 载体也不再伪装成 XML。
- 机制层面（REFERENCE 类型的 src 能让客户端加载包内 PEM）已由本实验证明；但换用新增 res/raw 的正式包是新的包结构，装真机前应至少重跑一次 rawca 臂做回归（aapt2 规范编译形态锚点已经验证过 @raw 引用的编译输出，风险主要在打包链路而非机制）。

---

## 这对非 root 真机意味着什么

**证据支持的推论：**

1. **信任来源完全在 APK 内部，不依赖任何设备级信任库改动。** 本实验在 apex/system/用户库三处均无 molt_ca 的环境下拿到 8443 TLS 200（清库有逐张 openssl 解析佐证，290 张零命中）；NSC 是应用级配置、随 APK 安装生效；独立复核还确认了客户端进程自身的 mount ns 里没有任何注入 CA（/proc/<pid>/mountinfo 的 conscrypt/cacerts 行数=0）。这条链路不需要 root。
2. **装包动作本身不需要 root。** 实验用 `adb install -r -d` 完成安装；签名者与现装改包版相同（gfrepack），覆盖安装可行。普通用户侧安装理论上不需要任何特权——但安装途径本身未验证，见下。

**未验证（超出证据的一律在此标明，不写成已验证）：**

1. **真机未验证。** 三臂 + 复核共五轮全部在模拟器（Mumu，root）上完成，未在真机上装过/跑过任何一轮。真机的 Android 版本、Conscrypt 行为、厂商对 NSC 的处理均可能不同。
2. **设置界面安装流程未验证。** 实验安装用的是 adb install -r；用户在真机上通过设置界面/文件管理器点击安装的流程没有走过——签名校验、厂商安全提示、分身/双开等环节未知。
3. **流量引导在非 root 下未解。** 本实验里游戏流量到达本地 gfserver，靠的是设备级 /etc/hosts + iptables REDIRECT（root 手段）。内嵌 CA 只解决"客户端信任我们出示的证书"，**不解决"流量怎么到我们服务器"**。非 root 真机上如何把 molt213.top 等域名的流量引导到本地/代理服务，本实验未涉及、未验证。
4. 其它遗留：所有 8443 判定窗口（五轮）都只出现 newserverList 一类请求，oss config 类 8443 请求从未在任何窗口出现——"两类 8443 请求都过"始终未验；NSC 解析器读 typed value 的 AOSP 源码层面复核未完成（两次抓源码网络失败：ECONNRESET/超时），以 aapt2 规范编译形态作为等价锚点，运行时行为已有差分证据兜底。

---

## 如果结论成立，怎么用

1. **装哪个包**：`D:/claude/gf/gfserver/repack/gf_cn_506_rawca.apk`（本工位已从 `.tmp/rawca/` 复制，未覆盖任何已有文件）。装它即启用内嵌 CA 方案。模拟器上已验证 `adb install -r -d` 覆盖安装成功（与现装改包版同签名者 gfrepack）。注意：当前模拟器上装的是还原臂重装的基线包（md5 `d228a160...`），要切内嵌 CA 方案需重装 rawca 包。
2. **还要不要导 CA**：**不要。** rawca 包内嵌 molt_ca，在三处信任库都没有 molt_ca 的环境下 8443 照常 200（臂 1 + 独立复核双重证明）。这是本实验相对基线包（gf_cn_506_userca_port.apk，src="user" 需要用户导入证书）的核心改进。另外注意：rawca 的 NSC 没有 src="user"，即使用户库里导了 CA 也不会被这个包采信（臂 1 在用户库清空后 8443 仍 200，反证 user 锚未参与）——所以换 rawca 包后，"导用户证书"那条老路对这个包是关闭的，也不需要。
3. **证书有效期到哪天**：内嵌的真 molt_ca 为 **2026-11-06 12:57:20 GMT → 2036-11-03 12:57:20 GMT**（10 年跨度【撰稿时复核 openssl -dates】）。到期前需换 CA 并重出包。对照用 sham 证书同跨度（2026-11-07 → 2036-11-04）。
4. **前提不变**：客户端要连的仍是本地 gfserver（hosts + iptables 把域名指过来）。这套流量引导在模拟器上是 root 手段；非 root 真机上未解决（见上一节第 3 条）。

---

## 成品包

- **路径**：`D:/claude/gf/gfserver/repack/gf_cn_506_rawca.apk`（复制自 `D:/claude/gf/.tmp/rawca/gf_cn_506_rawca.apk`；复制前确认 repack 目录无同名文件，未覆盖任何已有文件）
- **sha256**：`2898492c405f993669b566a4f3bdd1106f91f60fe3a4a509f8d3e97163a19c7c`【撰稿时复核】
- **字节数**：318,403,335 B【撰稿时复核】
- **md5**：`9a9a790941078260becf49710b158b12`【撰稿时复核】，与源文件一致，与臂 1 / 独立复核装到设备后设备端 md5sum 一致
- 撰稿时对本成品包重跑载体校验：`unzip -p <成品包> res/anim/aihelp_bottom_in.xml | md5sum` = `8b054dd5b2f9baa4d486ee4dc830e2e7`，与 molt_ca.pem 各处记录（臂 1 设备端解包、用户库备份、复核比对）同值【撰稿时复核】
- 撰稿时对源包重跑任务方预置 `check_embedded_ca.py`：rawca + molt_ca.pem => PASS，shamca + sham_ca.pem => PASS（输出原文见「这个包到底怎么改的」节）【撰稿时复核】

---

## 截图清理

- **本轮在 D:\claude\gf 下没有产生任何实验截图，未删除任何文件（removed=[]）。**
- 唯一一次截图发生在臂 1（设备 /data/local/tmp/rawca_arm_shot.png 与本地副本，均 2,940,187 字节，内容为选服界面），当臂看完即已删除，两侧均不存在；臂 2、臂 3、复核、清理工位均未截图。
- 清理工位全树扫描结论（2026-11-07，全部在本会话执行）：排除 gfserver/apk_cn/assets 与 gfserver/server/data/cdn/android3060 后全树共 2,212 个 png/jpg/jpeg；按"今天（2026-11-07）新建或修改"过滤，mtime 口径（find -newermt）与 btime 口径（find -newerBt，有效性已用 stat 验证）均为 0 张图片；候选集为空故未发生删除。文件名含 shot/screen/arm 的图片全树仅 1 张 `gfserver/tools/_art/cmp_onscreen_vs_ppsh.png`（1,090,658 字节，2026-10-05，非本轮产物，保留）；"arm" 子串匹配的 311 项实为 rawca_arm_stores 等证书库目录名，非截图。交叉验证当天被触碰的全部 2,213 个文件：图片扩展名 0 个，非 .mimosa 的活动全部在 .tmp（证书/哈希/logcat/脚本）、.zcode workflow 脚本、docs 与 repack|dist-phone 下工作流/文档/证书——均为证书、日志、脚本，按 ask 不删。
- **kept 名单（按 ask 保留）**：`_research/gh/lobera_preview.png`（667,093 B，调研素材）+ `_research/GFCN_SwitchServer/Icon/` 下 6 张抓包工具图标（HTTP_Catcher/Loon/Quantumult_X/Shadowrocket/Surge_4/Thor，2-3 KB）+ `gfserver/tools/_art/cmp_onscreen_vs_ppsh.png`。
- 复扫确认：图片总数仍 2,212，mtime/btime 属今天的图片均为 0，目录未被改动。

---

## 偏差与遗留汇总（如实记录，全部来自各工位回传）

1. NSC 补丁改了 9 字节而非任务书的 5 字节（rawValueIndex 清零那 4 B）；文件长度 672 B 不变。
2. NSC 字符串池残留 'user' 字样（补丁残留）；aapt2 与运行行为双重反证 user 锚未参与。
3. AOSP NSC 解析器源码层面复核未完成（两次抓源码网络失败），以 aapt2 34.0.0 规范编译形态作等价锚点；运行时差分行为已实测。
4. sham CA 的 serial/SKI 与 molt_ca 不同（换密钥必然结果）；EKU/KU/BC/SAN/DN/跨度已逐项对齐；AKI 显式未加（openssl 3.x 默认注入，需显式 x509_extensions 段避免）。
5. 设备侧未装真机、未做真机 TLS 判定（不碰设备是本工位约束）；两包均过 apksigner verify，签名者与现装改包版相同（gfrepack）。
6. AIHelp 客服界面底部弹窗动画资源已是 PEM 字节，该界面动画会异常（预期内牺牲，登录主链路不涉及）。
7. DEFLATED 条目重打包时重新压缩，压缩后尺寸与基线略有差异（未压缩内容 CRC 不变，testzip 全通过）。
8. apksigner 自动生成 .idsig 伴生文件（v4=false 副产品），不影响安装，留在交付目录。
9. apex tmpfs 持有者枚举约 65 个 ns（比预期的 4 个多，shared peer group 传播所致），nsumount/nsmount 均沿传播生效；臂 3 恢复后 holders=55（进程生死更迭所致）。四类关键 ns（init/shell/zygote64/zygote32/gfserver）均在，结果等效。
10. sham 臂客户端报 'Trust anchor for certification path not found' 而非签名校验失败字样；同主体异密钥下与"引用根本没加载出锚"不可区分，但判定不依赖区分（rawca 臂已证明引用机制能加载包内 PEM，sham 臂的作用是排除改包机制造假）。
11. 所有 8443 判定窗口只出现 newserverList 一类请求，oss config 类 8443 请求从未在任何窗口出现——"两类 8443 请求都过"始终未验。
12. 臂 3 用户库恢复是"备份还原"（cp -a 自第一臂备份），属主/权限/内容与实验前清单一致，非原始 inode。
13. 臂 1 手写 AXML 解析器输出错位已弃用，NSC 结论以 aapt2 dump xmltree 为准。
14. logcat TLS 失败 grep 覆盖全 buffer（含模拟器自身服务），计数 0，无混杂项需剔除。
15. 各臂判定后客户端均留在选服界面未做后续操作；臂间切换前均重新 force-stop。
16. check_embedded_ca.py 为任务方预置脚本（自写校验脚本被 Mimosa hook 拦截后确认改用预置，未对它做任何修改）；patch_nsc.py 开发中修过三个解析 bug，最终补丁经独立 aapt2 解析验证后才进造包。

**取证物清单（均为实验取证物，非报告）**：`D:/claude/gf/.tmp/rawca_arm_logcat.txt`（臂 1）、`D:/claude/gf/.tmp/rawca_arm_stores/`（臂 1 证书库副本）、设备侧 `/data/local/tmp/bak_rawca_arm/{user0,keychain}/`（用户库备份，臂 3 还原用）、`D:/claude/gf/.tmp/shamca_arm_logcat.txt`（臂 2）、`D:/claude/gf/.tmp/restore_arm_logcat.txt`（臂 3，151,367 B）、`D:/claude/gf/.tmp/review_judge/shamca_arm_logcat.txt`（复核）。截图均已删除，无留存。
