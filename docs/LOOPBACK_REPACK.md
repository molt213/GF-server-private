# 客户端改连 127.0.0.1（免 hosts / 免 iptables / 免导 CA）

日期：2026-11-07
产物：`gfserver/repack/gf_cn_506_local.apk`（318,403,335 B，gfrepack 密钥，可覆盖安装）

## 结论

把客户端里所有服务器 URL 换成 `127.0.0.1` 之后，**手机上不需要改 hosts、不需要 iptables 转发、不需要往
任何证书库里导 CA**。实测：apex 145 张（无 molt_ca）、`/system` 145 张（无 molt_ca）、两处用户证书库都空、
`/etc/hosts` 里三条 molt213 和 `gf-cn.cdn.sunborngame.com` 全部删掉、80→8080 的 REDIRECT 也删掉，
客户端仍然 8443 TLS 200、完整登录到主界面。

## 三个必须先想清楚的点

**1. 用 `127.0.0.1` 不能用 `localhost`。**
`molt_ca.pem` 的 SAN 里是 `IP Address:127.0.0.1`，**没有** `DNS:localhost`。写 localhost 会连接成功，
然后在主机名校验那一步被 `CertificateException` 拒掉。

**2. 端口必须显式写进 URL。**
设备上 `net.ipv4.ip_unprivileged_port_start = 1024`，非特权应用绑不了 80/443。好在上一轮改包时
端口就已经写死在 URL 里（`:8080` / `:8443`），本次不需要再处理。

**3. 服务端有 4 行代码必须一起改，否则全 404。**
见下面「服务端改动」。

## 客户端改了什么

`assets/bin/Data/Managed/Metadata/global-metadata.dat` 里 8 处字符串，全部**等长替换**：

| 旧 | 新 |
|---|---|
| `http://cdn-gfcn.molt213.top:8080/` ×3 | `http://127.0.0.1:8080/moltxxxxxx/` |
| `http://cdn-gfcn.molt213.top:8080/cartoon/` | `http://127.0.0.1:8080/moltxxxxxx/cartoon/` |
| `http://cdn-gfcn.molt213.top:8080/image/ImageConfig.txt` | `http://127.0.0.1:8080/moltxxxxxx/image/ImageConfig.txt` |
| `https://gfcn-transit01.molt213.top:8443/index.php` | `https://127.0.0.1:8443/moltxxxxxxxxxxxx/index.php` |
| `https://oss-gfcn-beijing.molt213.top:8443/android/HomePage.txt` | `https://127.0.0.1:8443/moltxxxxxxxxxxxxxx/android/HomePage.txt` |
| `https://oss-gfcn-beijing.molt213.top:8443/` | `https://127.0.0.1:8443/moltxxxxxxxxxxxxxx/` |

**为什么是等长替换**：这张 metadata 里 URL 有两种存法——连排的字面量（长度记在别处的表里），
和带 4 字节长度前缀的串表（14,198,2xx 那一带）。改短会让后者长度前缀对不上、前者要动字面量表，
所以统一用等长替换，把省下来的字符补成一段路径前缀 `/moltxxxxxx/`。

NSC 保持不动：`system` + `src=@0x7f01000c`（内置 CA），**没有** `user`。

工具：`.tmp/host127/patch_hosts.py`（打补丁，带读回自检）、`.tmp/host127/rebuild_apk.py`（重打包）。

## 服务端改动（`server/gfserver.py`）

```python
# _do_route 开头：把 /moltxxxxxx/ 这段填充前缀剥掉
_seg = path.split("/", 2)
if len(_seg) >= 2 and _seg[1].startswith("molt"):
    path = "/" + (_seg[2] if len(_seg) > 2 else "")

# OSS 配置表：原来按 Host 分流，换 127.0.0.1 后 Host 不再区分主机，改按路径形态认
if ((host in ("gf-cn.oss-cn-beijing.aliyuncs.com",
              "oss-gfcn-beijing.molt213.top",
              "127.0.0.1"))
        and (path.startswith("/android/") or path.endswith(".txt"))):
    return self.serve_oss(path)
```

第二处的 `path.startswith("/android/") or path.endswith(".txt")` 限制不能省：没有它，`/index.php`
也会被 OSS 那条吞掉，`newserverList` 直接 404。

## 验证证据（2026-11-07，MuMu Android 15 / x86_64）

清场后：

```
apex=145   system=145   89ef52f1.0 两处均 No such file
/data/misc/user/0/cacerts-added:        (空)
/data/misc/keychain/cacerts-added:      (空)
/etc/hosts: 无 molt213、无 gf-cn.cdn.sunborngame.com
iptables -t nat -S OUTPUT | grep -c REDIRECT = 0
```

重启客户端后的服务端日志：

```
GET 127.0.0.1 http://127.0.0.1/moltxxxxxx/image/ImageConfig.txt?r=...  body=0B [local=8080 tls=False]
   -> 200 cdn ImageConfig.txt (343B)
   [tls hello sni=None]
POST 127.0.0.1 http://127.0.0.1/moltxxxxxxxxxxxx/index.php  body=103B [local=8443 tls=True]
   body: c=game&a=newserverList&...&rnd=235084
   -> 200 newserverList (XML, 2 servers + gate node)
```

`logcat -d | grep -cE 'SSLHandshakeException|Trust anchor'` = **0**。
随后点进登录页再点「游戏开始」，`1000Battlepass/index`、`1000Mall/staticTables`、`1000Index/home`、
`1000Explore/balance` 全部 200，进到主界面（指挥官 M2）。

`[tls hello sni=None]` 是正常的：连的是 IP，不发 SNI；服务端只有一张证书，主机名校验走 IP SAN。

## 已知遗留

- metadata 里还有 9 处 `sunborngame.com`：崩溃上报（`gf-report-*`）、QA 环境（`gf1-local-game-qa`）、
  以及一个 `gfcn-transit.ly` 备用 transit。都不在登录链上，真机上会打不出去，无害。
- 真机未验：本次全在 root 模拟器上做。真机上还有一件事没解——服务端 App 能否长期常驻（后台保活）。
- 服务端改动必须先部署。只换客户端不换服务端，所有请求会 404。
