"""Parse the AssetBundleDataObject ('ResData') inside the OSS config bundle.

Field list = AssetBundleDataObject (typed_fields.v2.txt @63043, 44 fields).
Unity-serializable subset only (Dictionary/Concurrent/etc. are skipped by the
engine).  Layout rules = Unity 2018.4 serialized objects: every primitive
4-aligned, bool = 1 byte then align, string = len+bytes+align,
Hash128 = 16 bytes, List = count+items, trailing XLua DelegateBridge ref =
null PPtr (fileID=0, pathID=0).

Validates by consuming exactly len(raw).  On success prints the scalar block
and every list count.
"""
import struct
import sys

raw = open(r"D:\claude\gf\gfserver\tools\resdata_mono.bin", "rb").read()


class R:
    def __init__(self, b):
        self.b = b
        self.o = 0

    def align(self):
        self.o = (self.o + 3) & ~3

    def i32(self, _r=None):
        self.align()
        v = struct.unpack_from("<i", self.b, self.o)[0]
        self.o += 4
        return v

    def i64(self):
        self.align()
        v = struct.unpack_from("<q", self.b, self.o)[0]
        self.o += 8
        return v

    def u32(self):
        self.align()
        v = struct.unpack_from("<I", self.b, self.o)[0]
        self.o += 4
        return v

    def boolean(self, _r=None):
        v = self.b[self.o]
        self.o += 1
        self.align()
        return bool(v)

    def string(self, _r=None):
        n = self.i32()
        if n < 0 or n > 10_000_000:
            raise ValueError("bad string len %d at %d" % (n, self.o))
        s = self.b[self.o:self.o + n]
        self.o += n
        self.align()
        return s.decode("utf-8", "replace")

    def hash128(self):
        self.align()
        v = self.b[self.o:self.o + 16]
        self.o += 16
        return v.hex()

    def pptr(self):
        fid = self.i32()
        pid = struct.unpack_from("<q", self.b, (self.o + 7) & ~7 if False else self.o)[0] \
            if False else struct.unpack_from("<q", self.b, self.o)[0]
        # pathID is 8-byte but Unity 2018.4 aligns to 4 only; read unaligned:
        self.o += 8
        return (fid, pid)

    def list_of(self, fn):
        n = self.i32()
        return [fn(self) for _ in range(n)]


def resdata_item(r):
    """AssetBundleData.assetAllRes entry (class ResData, 8 fields;
    the trailing XLua DelegateBridge field is not serialized)."""
    d = {}
    d["pathKey"] = r.string()
    d["resName"] = r.string()
    d["abName"] = r.string()
    d["prefabName"] = r.string()
    d["hashCode"] = r.i32()
    d["packing"] = r.boolean()
    d["hasCodes"] = r.list_of(r.i32)
    return d


def ab_item(r):
    d = {}
    d["assetBundleName"] = r.string()
    d["resname"] = r.string()
    # hash:Hash128 is NOT serialized (skipped by Unity); next is hashString
    d["hashString"] = r.string()
    d["fileHash"] = r.string()
    d["fileHashs"] = r.list_of(r.string)
    d["crc"] = r.u32()
    d["sizeOriginal"] = r.i64()
    d["sizeCompress"] = r.i64()
    d["assetAllRes"] = r.list_of(resdata_item)
    return d


def bytes_item(r):
    d = {}
    d["fileName"] = r.string()
    d["resname"] = r.string()
    d["fileInABC"] = r.i32()
    d["fileHash"] = r.string()
    d["fileHashs"] = r.list_of(r.string)
    d["sizeOriginal"] = r.i64()
    d["sizeCompress"] = r.i64()
    # filePath is private in C# -> not serialized
    return d


r = R(raw)
r.i32()          # m_GameObject fileID
r.o += 8         # m_GameObject pathID
r.boolean()      # m_Enabled
r.i32()          # m_Script fileID
r.o += 8         # m_Script pathID
name = r.string()
print("m_Name:", name)

d = {}
d["clientVison"] = r.i32()
d["resVison"] = r.string()
d["resUrl"] = r.string()
d["resHttpsUrl"] = r.string()
d["appUrl"] = r.string()
for k in ("compressDataSize", "originalDataSize", "compressDataSizeHE", "originalDataSizeHE",
          "compressAddDataSize", "originalAddDataSize", "compressAddDataSizeHE", "originalAddDataSizeHE",
          "compressJPVoiceDataSize", "originalJPVoiceDataSize", "compressCNVoiceDataSize", "originalCNVoiceDataSize"):
    d[k] = r.i64()
for k in ("allDataFilesCount", "allDataFilesCountHE", "addDataFilesCount", "addDataFilesCountHE",
          "voiceFilesCount", "downloadCount"):
    d[k] = r.i32()
d["daBaoTime"] = r.string()
d["unityVision"] = r.i32()
d["hexie"] = r.boolean()
d["downloadCheck"] = r.boolean()
d["beginFullSourceCheck"] = r.boolean()
for k in ("AllDataFileName", "AllDataFileNameHE", "AddDataFileName", "AddDataFileNameHE",
          "JPVoiceFileName", "checkFileFlag"):
    d[k] = r.string()
for nm, fn in (("passivityAssetBundles", ab_item), ("BaseAssetBundles", ab_item),
               ("AddAssetBundles", ab_item), ("bytesData", bytes_item),
               ("JPVoiceAssetBundles", ab_item), ("CNVoiceAssetBundles", ab_item)):
    r.align()
    n = struct.unpack_from("<i", raw, (r.o + 3) & ~3)[0] if False else None
    r.o = (r.o + 3) & ~3
    cnt = struct.unpack_from("<i", raw, r.o)[0]
    print("[list] %-22s at %d count=%d" % (nm, r.o, cnt))
    d[nm] = r.list_of(fn)
d["encryptABNames"] = r.list_of(r.string)
print("[list] encryptABNames at end, count", len(d["encryptABNames"]))
d["tips"] = r.list_of(r.string)
d["prefabVision_count"] = r.i32()   # List<unk#61165>; hope 0
if d["prefabVision_count"] != 0:
    raise ValueError("prefabVision non-empty: %d" % d["prefabVision_count"])
d["_ctor_pptr"] = r.pptr()

print("consumed %d of %d  (residual %d)" % (r.o, len(raw), len(raw) - r.o))
if r.o != len(raw):
    print("!! LENGTH MISMATCH — layout wrong")
    sys.exit(1)

for k, v in d.items():
    if isinstance(v, list):
        print("%-24s list[%d]" % (k, len(v)))
        if v and isinstance(v[0], dict):
            it = dict(v[0])
            if it.get("hash"):
                it["hash"] = it["hash"][:16] + "..."
            print("      first:", it)
    elif isinstance(v, str) and len(v) > 70:
        print("%-24s %r..." % (k, v[:70]))
    else:
        print("%-24s %r" % (k, v))
