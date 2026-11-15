"""M4: batch-repack PC bundles into Android-loadable bundles.

Queue = the real manifest's bundle entries (tools/resdata_mono.bin) matched to
files in the PC client's StreamingAssets/Res/Pc by normalized name.  Each entry
is converted with repack_bundle's pipeline (shader/texture/sprite swaps +
target_platform=Android) and streamed out as a TAR on STDOUT, so the tool
itself never writes files:

  python tools/repack_batch.py --limit 60 > tools/_repack_chunk.tar 2> log
  tar -xf tools/_repack_chunk.tar -C server/data/cdn/android3060/

Naming: reuse the file name already present in the target dir when it matches
(those are the names the client actually requested); otherwise
<hashString><normalizedAbName>.ab.  The server's suffix index resolves the
client's own <62-char-prefix><name>.ab names to these files.

Progress + a result line per bundle go to STDERR; the TAR carries only bundles.
"""
import argparse
import json
import os
import re
import sys
import tarfile
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import repack_bundle as rb          # noqa: E402  (pipeline lives there)
import trim_manifest as tm          # noqa: E402  (manifest parse + norm)

MANIFEST = os.path.join(BASE, "resdata_mono.bin")
PC_DIR = rb.PC_DIR
TARGET = os.path.join(os.path.dirname(BASE), "server", "data", "cdn", "android3060")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def pc_index():
    """normalized PC file name -> path (7k files, cheap)."""
    out = {}
    for fn in os.listdir(PC_DIR):
        if fn.endswith(".ab"):
            out.setdefault(tm.norm(fn[:-3]), os.path.join(PC_DIR, fn))
    return out


def target_index():
    out = []
    if os.path.isdir(TARGET):
        for fn in os.listdir(TARGET):
            if fn.endswith(".ab"):
                out.append((tm.norm(fn[:-3]), fn))
    return out


def pick_name(hash_string, ab_name, existing):
    key = tm.norm(ab_name)
    hits = sorted(fn for k, fn in existing if k.endswith(key))
    if hits:
        return hits[0]
    return "%s%s.ab" % (hash_string, key)


def find_pc(key, pcs):
    """PC bundle for a normalized content name.

    The PC client keeps more than one file for a few content names (two
    hash prefixes); pick deterministically instead of bailing out.
    """
    if key in pcs:
        return pcs[key]
    hits = sorted(p for k, p in pcs.items() if k.endswith(key))
    return hits[0] if hits else None


def lcs_len(a, b):
    n = 0
    for x, y in zip(reversed(a), reversed(b)):
        if x != y:
            break
        n += 1
    return n


def queue_from_404(log_path, pcs):
    """客户端请求过但服务端 404 的包（不在清单里、PC 侧却常有的内容）。

    请求名 = <不定长 hash 前缀><内容名>.ab，前缀长度不固定，所以用"最长公共
    后缀"反查 PC 文件：要求 >= 14 字符且与次优至少差 4（避免喂错包）。
    """
    import re
    names = set()
    with open(log_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.search(r"404 android3060 miss (\S+)", line)
            if m:
                s = m.group(1)
                names.add(tm.norm(s[:-3] if s.endswith(".ab") else s))
    out, skipped = [], []
    for n in sorted(names):
        best = second = None
        bl = sl = 0
        for k, p in pcs.items():
            L = lcs_len(n, k)
            if L > bl:
                best, second, bl, sl = p, best, L, bl
            elif L > sl:
                second, sl = p, L
        if best and bl >= 14 and bl - sl >= 4:
            out.append((n, best, bl))
        else:
            skipped.append((n, bl, sl))
    log("404 names=%d matched=%d skipped=%d" % (len(names), len(out), len(skipped)))
    for n, bl, sl in skipped[:8]:
        log("   skip %-50s best=%d second=%d" % (n[-50:], bl, sl))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated normalized content names")
    ap.add_argument("--from-dir", action="store_true",
                    help="only bundles already present in the target dir")
    ap.add_argument("--from-404", help="requests.log path: repack PC bundles the "
                    "client asked for but the server 404'd (gap fill)")
    ap.add_argument("--pc-extra", action="store_true",
                    help="pack every PC bundle matching NO manifest entry "
                         "(PC-era content the mobile manifest never knew); "
                         "output name = the PC file's own name")
    ap.add_argument("--mode", default="keep", choices=["keep", "rgba32", "etc2"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--min-size", type=int, default=0,
                    help="skip PC bundles smaller than this (bytes)")
    ap.add_argument("--max-size", type=int, default=0,
                    help="skip PC bundles larger than this (bytes)")
    ap.add_argument("--skip-existing", action="store_true",
                    help="skip bundles whose output file already exists")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    with open(MANIFEST, "rb") as f:
        raw = f.read()
    _head, _sc, lists, _enc, _tail = tm.parse(raw)
    pcs = pc_index()
    existing = target_index()
    log("manifest bundles=%d, PC files=%d, existing outputs=%d"
        % (len(lists["Base"]) + len(lists["Add"]), len(pcs), len(existing)))

    only = {tm.norm(x) for x in a.only.split(",")} if a.only else None
    existing_keys = {k for k, _fn in existing}

    if a.pc_extra:
        mkeys = {tm.norm(it["assetBundleName"])
                 for lst in ("Base", "Add") for it in lists[lst]}
        have = {k for k, _fn in existing}
        queue = []
        for k, pc in sorted(pcs.items()):
            if any(len(mk) >= 6 and k.endswith(mk) for mk in mkeys):
                continue            # 清单内条目，走 --from-dir 常规管线
            if any(len(k) >= 6 and hk.endswith(k) for hk in have):
                continue            # 已经打包过了
            queue.append((k, pc, os.path.basename(pc), os.path.getsize(pc)))
        log("pc-extra queue=%d" % len(queue))
    elif a.from_404:
        pairs = queue_from_404(a.from_404, pcs)
        have = {k for k, _fn in existing}
        # content keys, longest first: a 404'd request name is
        # <hash-prefix><content>.ab with the prefix cut off by the log
        # (name[-70:]), so the content is the longest manifest key the name
        # ends with.  Presence must be checked at content level -- the same
        # content may already sit in the target dir under a different hash
        # prefix (that is exactly how the last fill round made 485
        # same-content duplicates).
        mkeys = sorted({tm.norm(it["assetBundleName"])
                        for lst in ("Base", "Add") for it in lists[lst]},
                       key=len, reverse=True)
        queue = []
        for n, pc, _bl in pairs:
            fn = os.path.basename(pc)
            key = tm.norm(fn[:-3])
            content = next((mk for mk in mkeys
                            if len(mk) >= 6 and n.endswith(mk)), "")
            if content and any(k.endswith(content) for k in have):
                continue                       # 该内容已有产物（换了前缀也算）
            if any(k.endswith(key) or key.endswith(k) for k in have):
                continue                       # 已经有同名产物了
            queue.append((key, pc, fn, os.path.getsize(pc)))
        log("gap queue=%d" % len(queue))
    else:
        queue, skipped = [], 0
        seen = set()
        for lst in ("Base", "Add"):
            for it in lists[lst]:
                key = tm.norm(it["assetBundleName"])
                if key in seen:
                    continue
                seen.add(key)
                if only is not None and key not in only:
                    continue
                if a.from_dir and not any(k.endswith(key) for k in existing_keys):
                    continue
                pc = find_pc(key, pcs)
                if pc is None:
                    continue
                size = os.path.getsize(pc)
                if a.min_size and size < a.min_size:
                    skipped += 1
                    continue
                if a.max_size and size > a.max_size:
                    skipped += 1
                    continue
                name = pick_name(it["hashString"], it["assetBundleName"], existing)
                if a.skip_existing and any(n == name for _k, n in existing):
                    skipped += 1
                    continue
                queue.append((it["assetBundleName"], pc, name, size))
        log("queue=%d skipped=%d" % (len(queue), skipped))
    if a.limit:
        queue = queue[:a.limit]
        log("limited to %d" % len(queue))
    if a.dry_run:
        for abn, pc, name, size in queue[:20]:
            log("  %-46s %8d -> %s" % (abn, size, name))
        return

    msrc = rb.MobileSource(rb.INDEX)
    tf = tarfile.open(fileobj=sys.stdout.buffer, mode="w|")
    ok = fail = 0
    t0 = time.time()
    for i, (abn, pc, name, size) in enumerate(queue, 1):
        t1 = time.time()
        try:
            out, stats = rb.convert(pc, a.mode, msrc)
            info = tarfile.TarInfo(name)
            info.size = len(out)
            info.mtime = int(time.time())
            tf.addfile(info, __import__("io").BytesIO(out))
            ok += 1
            log("[%d/%d] ok   %-44s %9d -> %9d (%.1fs) %s"
                % (i, len(queue), abn[:44], size, len(out), time.time() - t1,
                   " ".join("%s=%d" % kv for kv in sorted(stats.items()) if kv[1])))
        except Exception as e:
            fail += 1
            log("[%d/%d] FAIL %-44s %s: %r" % (i, len(queue), abn[:44],
                                               type(e).__name__, e))
    tf.close()
    log("done: ok=%d fail=%d in %.1fs" % (ok, fail, time.time() - t0))


if __name__ == "__main__":
    main()
