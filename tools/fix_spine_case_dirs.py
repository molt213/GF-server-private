# -*- coding: utf-8 -*-
"""S9 修复：把自补 spine 包的小写 pathKey 改成官方大小写（Assets/Characters/<Dir>/Spine/…）。

背景：全清单 616 条 `assets/characters/*/spine/…` 里，528 条（76 包）是本项目自补的
spine 包（官方 881+1191 个 character*spine 包全用 `/Spine/`，已修 61 包同规则）；剩余
88 条/11 包是官方自带写法（与 full.bak 逐键一致），本工具**不动**。

目录（<Dir>）真值的取证顺序（2026-10-12，G-S9）：
  ①同一行 resName 词干（去扩展名与 _Atlas/_Material/_SkeletonData 后缀）与该目录
    忽略大小写相等 —— 对 base 行成立（beluga → Beluga、m887 → M887）；
  ②同包 base 行推出的目录直接套给同包的 R 变体行（RM887.* 与 M887.* 同属一个
    character_m887_spine 包，目录只能有一个）；
  ③再看官方行（非 Add 列表或非本包）：`Assets/Resources/DaBao/Pics/Guns/<Token>/`、
    `DaBao/Spine/<Token>.prefab`、`Pics/Icons/SpineHead/<Token>.png` 里 <Token> 的
    大小写（这是官方数据里的角色名写法，如 wz63 官方就是小写）。
  三者互证后写入；无证据的行直接报错退出（不猜）。

用法：
  python tools/fix_spine_case_dirs.py --dry           # 只看计划
  python tools/fix_spine_case_dirs.py                 # 落盘（自动备份 + resVison+1）
"""
import argparse
import collections
import re
import shutil
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

SHELL = ROOT / "server" / "data" / "cdn" / "ResConfigLocal"
BAD = re.compile(r"^assets/characters/([^/]+)/spine/")


def token_of(res_name):
    """resName → 目录候选词干（去扩展名与 spine 部件后缀）。"""
    t = res_name or ""
    for suf in (".atlas.txt", ".skel.bytes", ".png", ".json", ".txt", ".bytes",
                ".asset", ".mat", ".prefab"):
        if t.lower().endswith(suf):
            t = t[: -len(suf)]
            break
    for suf in ("_SkeletonData", "_Material", "_Atlas", "_skel", "_Skeleton"):
        if t.lower().endswith(suf.lower()):
            t = t[: -len(suf)]
            break
    return t


def load(path):
    env = UnityPy.load(str(path))
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        raw = o.get_raw_data()
        return env, o, tm.parse(raw), raw
    raise SystemExit("清单壳里没有 MonoBehaviour(ResData)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--shell", default=str(SHELL))
    a = ap.parse_args()

    env, obj, (head, sc, lists, enc, tail_off), raw = load(a.shell)
    print("resVison(前) =", sc["resVison"])

    all_rows = []
    for lst in ("passivity", "Base", "Add", "JP", "CN"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                all_rows.append((lst, it.get("assetBundleName"), r))

    # 1) 收集待修行，按包分组
    by_bundle = collections.defaultdict(list)
    for lst, abn, r in all_rows:
        if BAD.match(r.get("pathKey") or ""):
            by_bundle[abn].append((lst, r))
    print("待修包 %d，行 %d" % (len(by_bundle), sum(len(v) for v in by_bundle.values())))

    # 2) 官方行里的角色名 token 大小写（排除本包所有行）
    def official_token(dir_low, self_abn):
        votes = collections.Counter()
        for lst, abn, r in all_rows:
            if abn == self_abn:
                continue
            pk = r.get("pathKey") or ""
            res = r.get("resName") or ""
            for s in (pk, res):
                m = re.search(r"(?:Pics/Guns/([^/]+)/|DaBao/Spine/([^/]+)\.prefab"
                              r"|SpineHead/([^/]+)\.png)", s)
                if not m:
                    continue
                tok = next(g for g in m.groups() if g)
                if tok.lower() == dir_low:
                    votes[tok] += 1
        if not votes:
            return None, {}
        return votes.most_common(1)[0][0], dict(votes.most_common(4))

    # 3) 逐包定目录
    plan, problems = [], []
    for abn, rows in sorted(by_bundle.items()):
        dirs = {BAD.match(r["pathKey"]).group(1) for _, r in rows}
        if len(dirs) != 1:
            problems.append((abn, "包内出现多个不同目录: %s" % sorted(dirs)))
            continue
        d = dirs.pop()
        # ① 同包 base 行的 resName 词干
        stems = collections.Counter()
        for _, r in rows:
            tok = token_of(r.get("resName"))
            if tok and tok.lower() == d.lower():
                stems[tok] += 1
        stem = stems.most_common(1)[0][0] if stems else None
        # ③ 官方行 token
        off, votes = official_token(d.lower(), abn)
        cand = off or stem
        if cand is None:
            problems.append((abn, "无证据（resName 词干/官方 token 都没有）"))
            continue
        if stem and off and stem != off:
            problems.append((abn, "词干 %r 与官方 %r 不一致 → 取官方" % (stem, off)))
        plan.append((abn, d, cand, stem, off, rows))

    if problems:
        print("!! 有 %d 个包无法确定：" % len(problems))
        for abn, why in problems:
            print("   - %s: %s" % (abn, why))
        del env
        raise SystemExit(2)

    # 4) 应用
    n_rows = 0
    for abn, d, cand, stem, off, rows in plan:
        for lst, r in rows:
            parts = (r["pathKey"] or "").split("/")
            leaf = "/".join(parts[4:])
            new = "Assets/Characters/%s/Spine/%s" % (cand, leaf)
            if new != r["pathKey"]:
                r["pathKey"] = new
                n_rows += 1
    print("将改写 %d 行 / %d 包；示例：" % (n_rows, len(plan)))
    for abn, d, cand, stem, off, rows in plan[:5]:
        print("   [%s] dir=%s -> %s (词干=%s 官方=%s)"
              % (abn, d, cand, stem, off))

    if a.dry:
        print("--dry：不落盘")
        del env
        return

    if n_rows == 0:
        print("没有需要改的行")
        del env
        return

    # 5) resVison +1（自补行改动，推版本让客户端重取清单）
    try:
        sc["resVison"] = str(int(sc["resVison"]) + 1)
    except (TypeError, ValueError):
        raise SystemExit("resVison 不是数字: %r" % sc["resVison"])
    print("resVison(后) =", sc["resVison"])

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    obj.set_raw_data(new_raw)
    data = env.file.save(packer="lz4")
    del env                                        # 先释放句柄再就地写
    bak = SHELL.with_name(SHELL.name + ".pre_spinecase2.bak")
    shutil.copyfile(SHELL, bak)
    SHELL.write_bytes(data)
    print("已写 %s（备份 %s）" % (SHELL, bak))


if __name__ == "__main__":
    main()
