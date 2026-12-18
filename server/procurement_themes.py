"""Local, selectable dorm procurement themes. No account data here."""
import json
import os
from functools import lru_cache

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DEFAULT = (0, False, 0)


@lru_cache(maxsize=1)
def catalog():
    with open(os.path.join(DATA, "procurement_themes.json"), encoding="utf-8") as f:
        raw = json.load(f)
    return ({x["id"]: x for x in raw["themes"]},
            {x["id"]: x for x in raw["furniture"] if x["rank"] == 5},
            {x["id"] for x in raw["furniture"] if x["rank"] in (3, 4)})


def validate(tid, full, suite):
    if type(tid) is not int or type(full) is not bool or type(suite) is not int:
        raise ValueError("invalid theme")
    if not tid and not suite and not full:
        return DEFAULT
    themes, suites, _ = catalog()
    if tid not in themes or (suite and suite not in suites) or not 0 <= suite < 128:
        raise ValueError("unknown pool")
    return tid, full, suite


def selected(path):
    try:
        with open(path, encoding="utf-8") as f:
            return validate(*json.load(f).get("theme", DEFAULT))
    except (ValueError, KeyError, AttributeError, TypeError, OSError):
        return DEFAULT


def choices(tid, full, suite):
    theme = catalog()[0][tid]
    rows = theme["items"]
    # Older sets often moved to black cards. This is a local approximation.
    standard = [x for x in rows if x[2] in (2, 3)]
    return rows if full else (standard or [x for x in rows if x[2] == 0])


def pool_id(tid, full, suite):
    # Every variant has a distinct ID. Old open previews cannot spend in a new pool.
    return 3000 + (tid * 2 + int(full)) * 128 + suite


@lru_cache(maxsize=1)
def official_banners():
    path = os.path.join(DATA, "procurement_banners.json")
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        return {int(k): str(v) for k, v in raw.items() if v}
    except (OSError, ValueError, TypeError):
        return {}


def banner(tid):
    hit = official_banners().get(tid)
    if hit and os.path.isfile(os.path.join(DATA, "cdn", hit)):
        return hit
    if tid == 97:
        return "banner_LetterV2025_re.jpg"
    if tid == 90:
        return "banner_LostWorldV2024_re.jpg"
    return "local_procurement_v2_%02d.png" % tid


def make_banner(tid):
    """Render a local text label used by the client in its banner list."""
    if not tid:
        return
    filename = os.path.join(DATA, "cdn", banner(tid))
    if os.path.isfile(filename) and os.path.getsize(filename) > 0:
        return
    from java import jint
    from android.graphics import Bitmap, Canvas, Paint, BitmapFactory, Rect
    from java.io import FileOutputStream
    bmp = Bitmap.createBitmap(1873, 596, Bitmap.Config.ARGB_8888)
    tmp = filename + ".tmp"
    try:
        canvas = Canvas(bmp)
        canvas.drawColor(jint(-15328988))
        p = Paint(1)
        def text(x, y, size, color, value, weight=False):
            p.setTextSize(float(size))
            p.setColor(jint(color))
            p.setFakeBoldText(weight)
            canvas.drawText(value, float(x), float(y), p)
        gold = -167363
        p.setColor(jint(gold))
        canvas.drawRect(0., 0., 22., 596., p)
        text(88, 118, 36, gold, "G F    /    COLLECTION     %02d" % tid, True)
        name = catalog()[0][tid]["name"]
        text(80, 318, min(94, 730 // max(len(name), 1)), -1, name, True)
        text(88, 454, 36, -4010545, "宿舍采购    /    主题装扮")
        p.setFilterBitmap(True)
        for i in range(3):
            path = os.path.join(DATA, "theme_icons", "%02d_%d.png" % (tid, i))
            image = BitmapFactory.decodeFile(path)
            if image is None:
                raise OSError("Missing theme portrait")
            try:
                left = 860 + i * 335
                source = Rect(0, 0, image.getWidth()//2, image.getHeight()*9//10)
                canvas.drawBitmap(image, source, Rect(left, 0, left+327, 596), p)
            finally:
                image.recycle()
        out = FileOutputStream(tmp)
        try:
            if not bmp.compress(Bitmap.CompressFormat.PNG, 100, out):
                raise OSError("banner")
        finally:
            out.close()
        os.replace(tmp, filename)
    finally:
        bmp.recycle()


def add_pool(selection, pools, prizes, furniture, skins, fallback, furniture_cost, skin_cost):
    tid, full, suite = selection
    if not tid or not pools:
        return pools, prizes
    themes, _, common = catalog()
    picked = themes[tid]
    allowed = common | ({suite} if suite else set())
    fids = sorted({int(x["id"]) for x in furniture if int(x["classes"]) in allowed})
    valid = {int(x["id"]) for x in skins if not int(x.get("is_hidden") or 0)
             and int(x.get("class_id") or 0) == picked["class"]}
    sids = [x[0] for x in choices(*selection)]
    if not fids or not sids or not set(sids) <= valid or len(fids) + len(sids) >= 1000:
        return pools, prizes
    pool = pool_id(*selection)
    image = banner(tid)
    if not os.path.isfile(os.path.join(DATA, "cdn", image)):
        image = fallback
    row = dict(pools[0], id=pool, name=picked["name"], type=2, sort=pool,
               banner=image, preview=image)
    for x in pools:
        x["type"] = 1
    pools.insert(0, row)
    # Append after the black-card rows to keep all original prize IDs stable.
    seq = pool * 1000
    for kind, items, cost in [(1, fids, furniture_cost), (2, sids, skin_cost)]:
        for item in items:
            seq += 1
            prizes.append(dict(id=seq, item_id=item, item_type=kind, pool=str(pool),
                               exchange_cost=cost, is_exchange=1,
                               blackcard_exchange_cost=0, is_blackcard_exchange=0))
    return pools, prizes

