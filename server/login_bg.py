"""Local selector for historical Girls' Frontline login/hot-update backgrounds."""
import json
import os
import threading

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
CDN = os.path.join(DATA, "cdn")
CATALOG_PATH = os.path.join(DATA, "login_backgrounds.json")
STATE_PATH = os.path.join(DATA, "login_bg_state.json")
IMAGE_CONFIG_PATH = os.path.join(CDN, "ImageConfig.txt")
DEFAULT_ID = "default"
DEFAULT_FILE = "background20220825.png"

_LOCK = threading.Lock()


def catalog():
    items = [{"id": DEFAULT_ID, "name": "默认 · 2022 慢休克（原版）", "file": DEFAULT_FILE}]
    try:
        with open(CATALOG_PATH, encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, list):
            for row in raw:
                if not isinstance(row, dict):
                    continue
                bid = str(row.get("id") or "").strip()
                fn = str(row.get("file") or "").strip()
                nm = str(row.get("name") or bid).strip()
                if bid and bid != DEFAULT_ID and fn and os.path.isfile(os.path.join(CDN, fn)):
                    items.append({"id": bid, "name": nm, "file": fn})
    except (OSError, ValueError, TypeError):
        pass
    return items


def selected_id():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            bid = str(json.load(f).get("id") or DEFAULT_ID)
        by_id = {x["id"]: x for x in catalog()}
        if bid in by_id:
            return bid
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return DEFAULT_ID


def selected_item():
    bid = selected_id()
    for x in catalog():
        if x["id"] == bid:
            return x
    return {"id": DEFAULT_ID, "name": "默认 · 2022 慢休克（原版）", "file": DEFAULT_FILE}


def _rewrite_image_config(filename, is_default):
    default_lines = [
        "//图片名|是否会保存到本地|资源名\r\n",
        "//HotUpdateBackground|true|Background161101.png\r\n",
        "HotUpdateBackground|true|background20220825.png\r\n",
        "LoginBackground|true|\r\n",
        "HomeBackground|true|\r\n",
        "attendance1|true|\r\n",
        "attendance2|true|7b087f92143c0543_draw_251024001.png\r\n",
        "CDKey2|true|\r\n",
        "SevenSupply1|true|180712.jpg\r\n",
        "FirstPurchase1|true|\r\n",
    ]
    try:
        with open(IMAGE_CONFIG_PATH, "rb") as f:
            raw = f.read()
        # Preserve original file bytes/lines except HotUpdateBackground & LoginBackground
        text = raw.decode("latin1")
        lines = text.splitlines(True)
    except OSError:
        lines = default_lines

    out = []
    saw_hot = False
    saw_login = False
    for ln in lines:
        eol = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
        body = ln[:-len(eol)] if eol else ln
        if body.startswith("HotUpdateBackground|"):
            out.append("HotUpdateBackground|true|%s%s" % (filename, eol or "\r\n"))
            saw_hot = True
        elif body.startswith("LoginBackground|"):
            login_val = "" if is_default else filename
            out.append("LoginBackground|true|%s%s" % (login_val, eol or "\r\n"))
            saw_login = True
        else:
            out.append(ln)
    if not saw_hot:
        out.append("HotUpdateBackground|true|%s\r\n" % filename)
    if not saw_login:
        out.append("LoginBackground|true|%s\r\n" % ("" if is_default else filename))

    tmp = IMAGE_CONFIG_PATH + ".tmp"
    with open(tmp, "wb") as f:
        f.write("".join(out).encode("latin1"))
    os.replace(tmp, IMAGE_CONFIG_PATH)


def set_selected(bg_id):
    bid = str(bg_id or DEFAULT_ID).strip()
    by_id = {x["id"]: x for x in catalog()}
    if bid not in by_id:
        raise ValueError("unknown login background: %s" % bid)
    item = by_id[bid]
    fn = item["file"]
    if not os.path.isfile(os.path.join(CDN, fn)):
        raise ValueError("missing image file: %s" % fn)
    with _LOCK:
        os.makedirs(DATA, exist_ok=True)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"id": bid, "file": fn, "name": item["name"]}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_PATH)
        _rewrite_image_config(fn, bid == DEFAULT_ID)
    return item
