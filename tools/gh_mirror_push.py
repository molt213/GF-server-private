#!/usr/bin/env python3
"""git push 不通时的备用推送：经 GitHub Git Data API 把本地提交镜像到远端分支。

背景（2026-12-05 实测）：本机到 github.com:443 的直连被间歇重置、本地代理端口未开，
`git push` 走不通；而 api.github.com 直连可用、gh CLI 已登录。本工具用 `gh auth token`
取令牌，经 api.github.com 逐个提交创建 tree / commit 并前移分支引用（不覆盖历史）。

用法（仓库根）：
    python tools/gh_mirror_push.py --expect molt213/GF-server-private            # 推送
    python tools/gh_mirror_push.py --expect molt213/GF-server-private --dry-run  # 只读演练

注意：镜像出来的远端提交 sha 与本地不同。一旦用过本工具，本地 main 与 origin/main 即分叉
（内容一致、历史不同），之后 `git push` 会被拒（non-fast-forward）。要恢复 git 直推，先在
工作区干净时对齐：git fetch origin && git reset --hard origin/main

退出码：0 成功或已同步；2 用法/环境错误；3 缺令牌；4 远端状态无法识别（拒绝推送）；5 API 失败。
"""
import argparse
import base64
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
# 「远端已镜像到的位置 ↔ 对应的本地提交」记在仓库本地配置里（gf.ghMirror.* 两个键）。
KEY_REMOTE = "gf.ghMirror.remoteSha"
KEY_LOCAL = "gf.ghMirror.localSha"


class ApiError(Exception):
    def __init__(self, code, body):
        Exception.__init__(self, "GitHub API %s：%s" % (code, body[:400]))
        self.code = code


def run_git(args):
    """跑一条 git 命令，返回 (退出码, stdout 原始字节, stderr 文本)。"""
    r = subprocess.run(["git", "-c", "i18n.logOutputEncoding=utf-8"] + args,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    return r.returncode, r.stdout, r.stderr.decode("utf-8", "replace").strip()


def git(args):
    """跑一条 git 命令，返回 stdout 原始字节；失败抛 RuntimeError。"""
    code, out, err = run_git(args)
    if code != 0:
        raise RuntimeError("git %s 失败：%s" % (" ".join(args[:3]), err))
    return out


def is_ancestor(a, b):
    code, _, _ = run_git(["merge-base", "--is-ancestor", a, b])
    return code == 0


def load_state():
    code_r, out_r, _ = run_git(["config", "--local", "--get", KEY_REMOTE])
    code_l, out_l, _ = run_git(["config", "--local", "--get", KEY_LOCAL])
    if code_r != 0 or code_l != 0:
        return None
    return {"remote_sha": out_r.decode("ascii").strip(),
            "local_sha": out_l.decode("ascii").strip()}


def save_state(remote_sha, local_sha):
    git(["config", "--local", KEY_REMOTE, remote_sha])
    git(["config", "--local", KEY_LOCAL, local_sha])


class Gh(object):
    def __init__(self, token, proxy=None):
        self.token = token
        if proxy:
            handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        else:
            handler = urllib.request.ProxyHandler({})  # 直连 api.github.com
        self.opener = urllib.request.build_opener(handler)

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        last = None
        for attempt in range(4):
            req = urllib.request.Request(API + path, data=data, method=method)
            req.add_header("Authorization", "Bearer " + self.token)
            req.add_header("Accept", "application/vnd.github+json")
            req.add_header("X-GitHub-Api-Version", "2022-11-28")
            req.add_header("User-Agent", "gfserver-gh-mirror")
            if data is not None:
                req.add_header("Content-Type", "application/json")
            try:
                with self.opener.open(req, timeout=40) as resp:
                    raw = resp.read()
                    return json.loads(raw.decode("utf-8")) if raw else None
            except urllib.error.HTTPError as e:
                text = e.read().decode("utf-8", "replace")
                if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise ApiError(e.code, text)
            except (urllib.error.URLError, OSError) as e:
                last = e
                if attempt < 3:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise ApiError(0, str(last))


def parse_remote(url):
    m = re.match(r"(?:git@github\.com:|https?://(?:[^@/]+@)?github\.com/)(.+?)(?:\.git)?/?$",
                 url.strip())
    if not m:
        return None
    parts = m.group(1).split("/")
    if len(parts) != 2:
        return None
    return parts[0], parts[1]


def commit_meta(c):
    out = git(["log", "-1", "--format=%an%x00%ae%x00%aI%x00%cn%x00%ce%x00%cI%x00%B", c])
    name, email, adate, cname, cemail, cdate, msg = out.decode("utf-8").split("\0", 6)
    return {"name": name, "email": email, "date": adate}, \
        {"name": cname, "email": cemail, "date": cdate}, msg


def change_list(c):
    """提交 c 相对其首个父提交的变更：[(status, old_path|None, new_path)]。"""
    out = git(["diff-tree", "-r", "-z", "--root", "--no-commit-id",
               "--name-status", "-M", c])
    toks = [t for t in out.split(b"\0") if t]
    items, i = [], 0
    while i < len(toks):
        st = toks[i].decode("ascii", "replace")
        if st[0] in ("R", "C"):
            items.append((st, toks[i + 1], toks[i + 2]))
            i += 3
        else:
            items.append((st, None, toks[i + 1]))
            i += 2
    return items


def tree_mode(c, path):
    out = git(["ls-tree", "-z", c, "--", path])
    head = out.split(b"\0")[0]
    if not head:
        raise RuntimeError("提交 %s 里找不到 %s" % (c[:10], path.decode("utf-8", "replace")))
    return head.split(b" ")[0].decode("ascii")


def mirror_commit(gh, repo_api, c, parent_remote, branch, dry):
    author, committer, msg = commit_meta(c)
    items = change_list(c)
    if parent_remote:
        base_tree = gh.call("GET", repo_api + "/git/commits/" + parent_remote)["tree"]["sha"]
    else:
        base_tree = None
    entries = []
    for st, old, new in items:
        if old is not None:
            entries.append({"path": old.decode("utf-8"), "mode": "100644",
                            "type": "blob", "sha": None})
        if st == "D":
            continue
        path = new.decode("utf-8")
        mode = tree_mode(c, new)
        if mode == "160000":
            raise RuntimeError("不支持的子模块变更：%s" % path)
        data = git(["cat-file", "blob", c + ":" + path])
        try:
            text = data.decode("utf-8")
            if "\x00" in text:
                raise ValueError("binary")
            entries.append({"path": path, "mode": mode, "type": "blob", "content": text})
        except (ValueError, UnicodeDecodeError):
            if dry:
                entries.append({"path": path, "mode": mode, "type": "blob", "sha": "(blob)"})
            else:
                blob = gh.call("POST", repo_api + "/git/blobs", {
                    "content": base64.b64encode(data).decode("ascii"),
                    "encoding": "base64"})
                entries.append({"path": path, "mode": mode, "type": "blob",
                                "sha": blob["sha"]})
    full_msg = msg.rstrip("\n") + "\n\n(local commit " + c + ")"
    title = msg.splitlines()[0] if msg.strip() else "(无标题)"
    print("提交 %s：%d 个文件变更；%s" % (c[:10], len(entries), title))
    for e in entries:
        if e.get("sha", "") is None and "sha" in e:
            kind = "删除"
        elif "sha" in e:
            kind = "blob"
        else:
            kind = "文本 %d 字节" % len(e.get("content", ""))
        print("    %-8s %-12s %s" % (e["mode"], kind, e["path"]))
    if dry:
        return "(dry-run)"
    if entries:
        tree = gh.call("POST", repo_api + "/git/trees",
                       {"base_tree": base_tree, "tree": entries})["sha"]
    else:
        tree = base_tree
    new_commit = gh.call("POST", repo_api + "/git/commits", {
        "message": full_msg, "tree": tree,
        "parents": [parent_remote] if parent_remote else [],
        "author": author, "committer": committer})["sha"]
    gh.call("PATCH", repo_api + "/git/refs/heads/" + branch,
            {"sha": new_commit, "force": False})
    return new_commit


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="经 GitHub API 把本地提交镜像到远端分支")
    ap.add_argument("--expect", required=True, help="允许推送的 owner/repo，例如 molt213/GF-server-private")
    ap.add_argument("--branch", default="main")
    ap.add_argument("--proxy", default=None, help="可选的 HTTP 代理，如 http://127.0.0.1:12000")
    ap.add_argument("--dry-run", action="store_true", help="只读演练，不写任何东西")
    a = ap.parse_args()

    url = git(["remote", "get-url", "origin"]).decode("utf-8", "replace").strip()
    where = parse_remote(url)
    if not where or "/".join(where) != a.expect:
        print("拒绝：origin=%s 与 --expect %s 不符" % (url, a.expect))
        return 2
    owner, repo = where
    repo_api = "/repos/%s/%s" % (owner, repo)

    tok = subprocess.run(["gh", "auth", "token"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    token = tok.stdout.decode("utf-8", "replace").strip() if tok.returncode == 0 else ""
    if not token:
        print("缺令牌：`gh auth token` 没有返回令牌（先 gh auth login）")
        return 3
    gh = Gh(token, a.proxy)

    head = git(["rev-parse", "HEAD"]).decode("ascii").strip()
    remote = gh.call("GET", repo_api + "/git/ref/heads/" + a.branch)["object"]["sha"]
    if remote == head:
        if not a.dry_run:
            save_state(remote, head)
        print("镜像推送结果: status=in-sync remote=%s" % remote)
        return 0

    state = load_state()
    if is_ancestor(remote, head):
        base = remote
    elif state and state.get("remote_sha") == remote and is_ancestor(state.get("local_sha", ""), head):
        base = state["local_sha"]
    else:
        print("拒绝：远端 %s 既不在本地历史里，也不是上次镜像到的位置（git config 的 %s / %s）——"
              "远端可能被别处改动，请人工核对后再推" % (remote[:10], KEY_REMOTE, KEY_LOCAL))
        return 4
    commits = git(["rev-list", "--reverse", base + ".." + head]).decode("ascii").split()
    if not commits:
        if not a.dry_run:
            save_state(remote, head)
        print("镜像推送结果: status=in-sync remote=%s（本地提交与远端内容已一致）" % remote)
        return 0

    try:
        cur = remote
        done = 0
        for c in commits:
            if a.dry_run:
                mirror_commit(gh, repo_api, c, cur, a.branch, True)
                done += 1
            else:
                cur = mirror_commit(gh, repo_api, c, cur, a.branch, False)
                save_state(cur, c)
                done += 1
    except (ApiError, RuntimeError) as e:
        print("镜像推送结果: status=failed commits_done=%d reason=%s" % (done, e))
        return 5
    if a.dry_run:
        print("镜像推送结果: status=dry-run commits=%d remote=%s" % (done, remote[:10]))
        return 0
    save_state(cur, head)
    print("镜像推送结果: status=pushed commits=%d remote=%s" % (done, cur))
    return 0


if __name__ == "__main__":
    sys.exit(main())
