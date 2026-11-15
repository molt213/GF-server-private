#!/usr/bin/env python
"""Merge the captured official support teams into server/data/friends.json.

Source: .tmp/teamguns_raw.json — the raw Friend/teamGuns response read out of
the official PC client's memory (2026-11-05). It carries, for every friend:
  gun_with_friend.guns_with_friend_available    support echelon gun rows
  gun_with_friend.sangvis_with_friend_available iron-blood team rows
  fairy_with_friend_info[<uid>]                 that friend's fairy rows

Writes only the three keys the card and the support panel read (teams /
sangvis_info / fairy) plus two provenance keys. Everything else in each friend
row is preserved.

usage:
  python tools/merge_teamguns.py            # dry run, prints what would change
  python tools/merge_teamguns.py --write    # backup + write friends.json
"""
import io
import json
import shutil
import sys

SRC = r"D:\claude\gf\.tmp\teamguns_raw.json"
DST = r"D:\claude\gf\gfserver\server\data\friends.json"
BAK = r"D:\claude\gf\gfserver\server\data\friends.json.bak_teamguns"


def load(path):
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def i(v, d=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


def main():
    write = "--write" in sys.argv
    raw = load(SRC)
    blob = raw.get("gun_with_friend") or {}
    guns = blob.get("guns_with_friend_available") or []
    sang = blob.get("sangvis_with_friend_available") or []
    fairies = raw.get("fairy_with_friend_info") or {}

    by_uid_guns, by_uid_sang = {}, {}
    for r in guns:
        if isinstance(r, dict):
            by_uid_guns.setdefault(str(r.get("user_id")), []).append(r)
    for r in sang:
        if isinstance(r, dict):
            by_uid_sang.setdefault(str(r.get("user_id")), []).append(r)

    friends = load(DST)
    if not isinstance(friends, list):
        print("friends.json is not a list")
        return 1

    stats = {"friends": len(friends), "with_guns": 0, "with_sangvis": 0,
             "with_fairy": 0, "empty": 0, "changed": 0}
    empty_names = []
    for fr in friends:
        if not isinstance(fr, dict):
            continue
        uid = str(fr.get("uid") or fr.get("f_userid") or "")
        g = sorted(by_uid_guns.get(uid) or [],
                   key=lambda r: (i(r.get("group_id"), 1),
                                  i(r.get("location"))))
        s = sorted(by_uid_sang.get(uid) or [],
                   key=lambda r: (i(r.get("group_id"), 2),
                                  i(r.get("location"))))
        f = fairies.get(uid) or []
        if g:
            stats["with_guns"] += 1
        if s:
            stats["with_sangvis"] += 1
        if f:
            stats["with_fairy"] += 1
        if not (g or s or f):
            stats["empty"] += 1
            empty_names.append(str(fr.get("name") or uid))
            continue
        before = json.dumps([fr.get("teams"), fr.get("sangvis_info"),
                             fr.get("fairy")], sort_keys=True,
                            ensure_ascii=False)
        fr["teams"] = g
        fr["sangvis_info"] = s
        fr["fairy"] = f
        fr["team_source"] = "pc_teamguns_memory"
        fr["team_captured_at"] = "2026-11-05"
        after = json.dumps([g, s, f], sort_keys=True, ensure_ascii=False)
        if before != after:
            stats["changed"] += 1

    print(json.dumps(stats, ensure_ascii=False))
    if empty_names:
        print("no data for %d friends: %s" % (len(empty_names),
                                              empty_names[:12]))
    if not write:
        print("dry run — pass --write to update %s" % DST)
        return 0

    shutil.copyfile(DST, BAK)
    with io.open(DST, "w", encoding="utf-8") as fh:
        json.dump(friends, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print("wrote %s (backup %s)" % (DST, BAK))
    return 0


sys.exit(main())
