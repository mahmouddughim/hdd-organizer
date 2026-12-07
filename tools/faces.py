"""Find the people you choose in your photos and move each one's photos to Images\\People\\<Name>.

Fully offline: two small OpenCV models (face finder + face fingerprint) run on this computer.
Nothing is uploaded. Face crops and fingerprints stay on the drive in <Organized>\\_faces.
The console prints counts only, never file names.

    python faces.py --download                                    # one-time, ~37MB
    python faces.py --scan  --root E:\\Organized\\Images\\People --dest E:\\Organized
    python faces.py --page  --dest E:\\Organized                  # group faces, open the naming page
    python faces.py --names face-names.csv --dest E:\\Organized   # store the names you typed
    python faces.py --plan  --root E:\\Organized\\Images\\People --dest E:\\Organized [--group copy]
    python faces.py --execute --dest E:\\Organized                # move per plan, write undo log
"""
import argparse
import csv
import hashlib
import html
import io
import queue
import json
import os
import pickle
import shutil
import sys
import threading
import time
import urllib.request
import webbrowser
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import numpy as np

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")   # hide OpenCV backend notices

from sniff import needs_sniff, sniff_ext

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(os.path.dirname(HERE), ".models")
ZOO = "https://github.com/opencv/opencv_zoo/raw/main/models/"
MODELS = {
    "face_detection_yunet_2023mar.onnx": ZOO + "face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_recognition_sface_2021dec.onnx": ZOO + "face_recognition_sface/face_recognition_sface_2021dec.onnx",
}
DET, REC = (os.path.join(MODEL_DIR, n) for n in MODELS)

EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".heic", ".heif", ".tif", ".tiff", ".gif"}
SKIP_DIRS = {"$recycle.bin", "system volume information", "found.000"}
ORG_INTERNAL = ("_faces", "_undo", "_plan", "_labels", "_programs")
MAX_SIDE = 1280     # photos are analysed at this size; enough for faces, fast to decode
MIN_FACE = 48       # px at that size: smaller faces are strangers in the background
MIN_SCORE = 0.85    # face-finder confidence
SAME = 0.46         # average similarity needed to join a face to a group, or two groups together
MATCH = 0.42        # similarity to a named person's faces to count as that person
MARGIN = 0.06       # ...and this much more than to the next person
MIN_GROUP = 4       # smaller groups are not shown on the page
SHOW = 48           # faces shown per group at first
MORE = 300          # faces added by each "show more"
BATCH = 50          # groups added by each "more groups"
UNKNOWN = "_Unknown"   # Images\People\_Unknown: people you did not name, one folder each
TIERS = ((20, "20-plus"), (4, "4-to-19"), (2, "2-to-3"))   # by photos in the folder; the rest go to "single"


def say(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- models
def download():
    os.makedirs(MODEL_DIR, exist_ok=True)
    for name, url in MODELS.items():
        dest = os.path.join(MODEL_DIR, name)
        if os.path.exists(dest) and os.path.getsize(dest) > 100_000:
            continue
        req = urllib.request.Request(url, headers={"User-Agent": "hdd-organizer"})
        with urllib.request.urlopen(req, timeout=120) as r, open(dest + ".part", "wb") as f:
            shutil.copyfileobj(r, f)
        if os.path.getsize(dest + ".part") < 100_000:
            raise SystemExit(f"Download of {name} looks wrong (too small).")
        os.replace(dest + ".part", dest)
    load_models()
    say("Face models ready. Finding people now runs offline.")


_local = threading.local()


def load_models():
    import cv2
    if not hasattr(_local, "det"):
        if not (os.path.exists(DET) and os.path.exists(REC)):
            raise SystemExit("Face models are missing. Run 1-Setup.bat once (needs internet).")
        _local.det = cv2.FaceDetectorYN.create(DET, "", (320, 320), 0.7, 0.3, 5000)
        _local.rec = cv2.FaceRecognizerSF.create(REC, "")
    return _local.det, _local.rec


# ---------------------------------------------------------------- database
class DB:
    """files: path -> [size, mtime, [face ids]]; per face: path, area share, quality; emb: fingerprints."""

    def __init__(self, org):
        self.dir = os.path.join(org, "_faces")
        self.path = os.path.join(self.dir, "faces.pkl")
        self.files, self.face_path, self.face_area, self.emb = {}, [], [], []
        if os.path.exists(self.path):
            with open(self.path, "rb") as f:
                d = pickle.load(f)
            self.files, self.face_path, self.face_area = d["files"], d["face_path"], d["face_area"]
            self.emb = list(d["emb"])

    def save(self):
        os.makedirs(self.dir, exist_ok=True)
        emb = np.vstack(self.emb).astype(np.float32) if self.emb else np.zeros((0, 128), np.float32)
        with open(self.path + ".tmp", "wb") as f:
            pickle.dump({"files": self.files, "face_path": self.face_path, "face_area": self.face_area,
                         "emb": emb}, f, protocol=4)
        os.replace(self.path + ".tmp", self.path)

    def matrix(self):
        return np.vstack(self.emb).astype(np.float32) if self.emb else np.zeros((0, 128), np.float32)

    def thumb(self, fid):
        return os.path.join(self.dir, "thumbs", str(fid // 1000), f"{fid}.jpg")


def load_people(org):
    p = os.path.join(org, "_faces", "people.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_people(org, people):
    p = os.path.join(org, "_faces", "people.json")
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(people, f, ensure_ascii=False)
    os.replace(p + ".tmp", p)


# ---------------------------------------------------------------- scan
def skip_dirs(org, root):
    skip = {os.path.normcase(os.path.join(org, d)) for d in ORG_INTERNAL}
    if not os.path.normcase(root).startswith(os.path.normcase(org) + os.sep) and \
            os.path.normcase(root) != os.path.normcase(org):
        skip.add(os.path.normcase(org))
    return skip


def list_photos(root, org):
    skip = skip_dirs(org, root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS
                       and os.path.normcase(os.path.join(dirpath, d)) not in skip]
        for n in filenames:
            p = os.path.join(dirpath, n)
            ext = os.path.splitext(n)[1].lower()
            if not ext:
                try:
                    if needs_sniff(n, os.path.getsize(p)):
                        ext = sniff_ext(p)
                except OSError:
                    continue
            if ext in EXTS:
                yield p


def analyse(data):
    """Photo bytes -> list of (area share, quality, fingerprint, crop jpg bytes); None if unreadable."""
    import cv2
    from PIL import Image, ImageOps
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.draft("RGB", (MAX_SIDE, MAX_SIDE))
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            img = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    except Exception:
        return None
    det, rec = load_models()
    h, w = img.shape[:2]
    if min(h, w) < MIN_FACE:
        return []
    det.setInputSize((w, h))
    _, found = det.detect(img)
    out = []
    for row in (found if found is not None else []):
        fw, fh, score = row[2], row[3], row[-1]
        if score < MIN_SCORE or min(fw, fh) < MIN_FACE:
            continue
        crop = rec.alignCrop(img, row)
        feat = rec.feature(crop).flatten().astype(np.float32)
        feat /= np.linalg.norm(feat) + 1e-9
        ok, jpg = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 80])
        out.append((float(fw * fh / (w * h)), float(score) * min(fw, fh), feat, jpg.tobytes() if ok else b""))
    return out


def scan(root, org):
    import cv2
    cv2.setNumThreads(1)
    from PIL import Image, ImageFile
    ImageFile.LOAD_TRUNCATED_IMAGES = True
    Image.MAX_IMAGE_PIXELS = None
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    load_models()
    db = DB(org)
    say("Looking for photos...")
    photos = list(list_photos(root, org))
    seen = {os.path.normcase(p) for p in photos}
    prefix = os.path.normcase(root.rstrip("\\/") + os.sep)
    for p in [p for p in db.files if os.path.normcase(p).startswith(prefix) and os.path.normcase(p) not in seen]:
        for fid in db.files.pop(p)[2]:   # file gone: forget where its faces were
            db.face_path[fid] = None
    todo = []
    for p in photos:
        try:
            st = os.stat(p)
        except OSError:
            continue
        old = db.files.get(p)
        if old and old[0] == st.st_size and old[1] == int(st.st_mtime):
            continue
        todo.append((p, st.st_size, int(st.st_mtime)))
    say(f"Photos: {len(photos)}   already checked: {len(photos) - len(todo)}   to check now: {len(todo)}")
    start, last_save, faces_found, unreadable = time.time(), time.time(), 0, 0
    workers = max(2, min(8, (os.cpu_count() or 4) - 1))
    # One thread reads files in order (an external hard disk is slow when read in many places at
    # once); the others analyse the photos already in memory.
    q = queue.Queue(maxsize=workers * 3)

    def reader():
        for t in todo:
            try:
                with open(t[0], "rb") as f:
                    q.put((t, f.read()))
            except OSError:
                q.put((t, None))
        q.put(None)
    threading.Thread(target=reader, daemon=True).start()

    def work(t, data):
        return t, (analyse(data) if data is not None else None)

    def store(t, res):
        nonlocal faces_found, unreadable
        p, size, mtime = t
        fids = []
        if res is None:
            unreadable += 1
        for area, quality, feat, jpg in res or []:
            fid = len(db.emb)
            db.emb.append(feat)
            db.face_path.append(p)
            db.face_area.append(area)
            th = db.thumb(fid)
            os.makedirs(os.path.dirname(th), exist_ok=True)
            with open(th, "wb") as f:
                f.write(jpg)
            fids.append(fid)
        faces_found += len(fids)
        old = db.files.get(p)
        if old:
            for fid in old[2]:
                db.face_path[fid] = None
        db.files[p] = [size, mtime, fids]

    i = 0
    inflight = set()
    reading = True
    with ThreadPoolExecutor(workers) as pool:
        while reading or inflight:
            if reading:
                item = q.get()
                if item is None:
                    reading = False
                else:
                    inflight.add(pool.submit(work, *item))
            if inflight and (len(inflight) >= workers * 2 or not reading):
                done, inflight = wait(inflight, return_when=FIRST_COMPLETED)
                for fut in done:
                    store(*fut.result())
                    i += 1
                    if i % 500 == 0:
                        rate = i / (time.time() - start)
                        say(f"... {i}/{len(todo)} photos, {faces_found} faces  (~{(len(todo) - i) / rate / 60:.0f} min left)")
                if time.time() - last_save > 120:
                    db.save()
                    last_save = time.time()
    db.save()
    with_faces = sum(1 for p in photos if db.files.get(p) and db.files[p][2])
    say(f"Search finished: {with_faces} photos with faces, {faces_found} new faces, {unreadable} unreadable photos.")


# ---------------------------------------------------------------- grouping
def live_faces(db):
    return np.array([i for i, p in enumerate(db.face_path) if p], dtype=np.int64)


def group(E, ids):
    """Average-linkage grouping: a face joins a group, and two groups merge, only when the AVERAGE
    similarity between their members reaches SAME. Comparing with a group's normalised centre
    instead lets one big group drift into an "average face" that swallows everybody."""
    n = len(ids)
    sums = np.zeros((n, E.shape[1]), np.float32)
    cnt = np.zeros(n, np.float32)
    lab = np.empty(n, np.int64)
    k = 0
    for i in range(n):
        v = E[ids[i]]
        if k:
            sims = (sums[:k] @ v) / cnt[:k]
            j = int(sims.argmax())
            if sims[j] >= SAME:
                lab[i] = j
                sums[j] += v
                cnt[j] += 1
                continue
        lab[i] = k
        sums[k] = v
        cnt[k] = 1
        k += 1
    parent = np.arange(k)
    alive = np.arange(k)
    while len(alive) > 1:   # merge every pair of groups that are each other's closest, until none is left
        M = sums[alive] / cnt[alive, None]
        here = np.arange(len(alive))
        best = np.zeros(len(alive), np.int64)
        val = np.zeros(len(alive), np.float32)
        for c in range(0, len(alive), 2000):
            A = M[c:c + 2000] @ M.T
            A[np.arange(len(A)), np.arange(c, c + len(A))] = -1
            best[c:c + len(A)] = A.argmax(axis=1)
            val[c:c + len(A)] = A.max(axis=1)
        a = np.where((val >= SAME) & (best[best] == here) & (best > here))[0]
        if not len(a):
            break
        x, y = alive[a], alive[best[a]]
        sums[x] += sums[y]
        cnt[x] += cnt[y]
        parent[y] = x
        alive = alive[~np.isin(alive, y)]
    while k and (parent[parent] != parent).any():
        parent = parent[parent]
    groups = {}
    for i in range(n):
        groups.setdefault(int(parent[lab[i]]), []).append(int(ids[i]))
    return sorted(groups.values(), key=len, reverse=True)


def person_scores(E, people, Q):
    """For each fingerprint in Q: (best person, best score, second score). Score = mean of top-5 similarities."""
    names = [n for n in people if people[n]["pos"]]
    best = np.full(len(Q), -1, np.int64)
    s1 = np.full(len(Q), -1.0, np.float32)
    s2 = np.full(len(Q), -1.0, np.float32)
    for pi, n in enumerate(names):
        P = E[np.array(people[n]["pos"], np.int64)]
        sc = np.empty(len(Q), np.float32)
        for c in range(0, len(Q), 4096):
            sim = Q[c:c + 4096] @ P.T
            k = min(5, sim.shape[1])
            sc[c:c + 4096] = np.sort(np.partition(sim, -k, axis=1)[:, -k:], axis=1).mean(axis=1)
        better = sc > s1
        s2 = np.where(better, s1, np.maximum(s2, sc))
        best = np.where(better, pi, best)
        s1 = np.where(better, sc, s1)
    return names, best, s1, s2


def assign(db, people):
    """face id -> person name, for named faces and faces that clearly match a named person."""
    E = db.matrix()
    out = {}
    if not len(E):
        return out
    ids = live_faces(db)
    names, best, s1, s2 = person_scores(E, people, E[ids])
    neg = {n: set(people[n].get("neg", [])) for n in people}
    for fid, b, a1, a2 in zip(ids, best, s1, s2):
        if b >= 0 and a1 >= MATCH and a1 - a2 >= MARGIN and int(fid) not in neg[names[b]]:
            out[int(fid)] = names[b]
    for n in people:
        for fid in people[n]["pos"]:
            out[fid] = n
    return out


# ---------------------------------------------------------------- naming page
PAGE = """<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>تسمية الأشخاص</title>
<style>
:root{--bg:#faf8f4;--card:#fff;--ink:#1f2328;--muted:#5b6370;--line:#e4e0d8;--accent:#1f6feb;--bad:#cf222e;--ok:#1a7f37}
@media (prefers-color-scheme:dark){:root{--bg:#15171a;--card:#1d2024;--ink:#e8e6e3;--muted:#a2a8b1;--line:#33373d;--accent:#6ea8fe;--bad:#ff7b72;--ok:#5cc27a}}
*{box-sizing:border-box} body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 "Segoe UI",Tahoma,Arial,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 120px}
h1{font-size:1.5rem;margin:0 0 6px} p{margin:6px 0;color:var(--muted)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin:14px 0}
.card.named{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.head{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:8px}
.head b{min-width:7em} .muted{color:var(--muted);font-size:.9rem}
input,button{font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px 10px}
.grid{display:flex;flex-wrap:wrap;gap:4px}
.grid img{width:72px;height:72px;border-radius:6px;cursor:pointer;border:3px solid transparent;object-fit:cover}
.grid img.no{border-color:var(--bad);opacity:.45}
.save{position:fixed;bottom:16px;left:50%;transform:translateX(-50%);background:var(--accent);color:#fff;border:0;
  padding:12px 28px;border-radius:999px;font-weight:700;box-shadow:0 4px 16px rgba(0,0,0,.2);cursor:pointer}
.done{color:var(--ok);font-weight:600}
</style></head><body><main>
<h1>من هؤلاء؟</h1>
<p>كل بطاقة مجموعة وجوه متشابهة. اكتب اسم الشخص للبطاقات التي تريدها فقط، واترك الباقي فارغًا.</p>
<p>إذا كان في البطاقة وجه لشخص آخر فاضغط عليه ليُستبعد (يظهر بإطار أحمر). لتسمية المستبعدين اضغط «انقل المستبعدين إلى بطاقة جديدة».</p>
<p>إذا تكرر الشخص في أكثر من بطاقة فاكتب الاسم نفسه فيها. الاسم يشمل <b>كل</b> وجوه البطاقة، حتى التي لم تعرضها بعد.</p>
<p>الأسماء المكتوبة مسبقًا اقتراحات من مرات سابقة: امسحها إذا كانت خاطئة.</p>
<p>كل ما تكتبه يُحفظ تلقائيًا في هذا المتصفح: إذا أغلقت الصفحة وفتحتها لاحقًا تجده كما تركته. لكن في النهاية اضغط «حفظ الأسماء» لتصل الأسماء إلى الأداة.</p>
<p>هذه الصفحة تعمل على جهازك فقط ولا ترسل شيئًا إلى أي مكان.</p>
<p><span id="count"></span> <span id="auto" class="muted"></span> <span id="saved" class="done"></span></p>
<datalist id="names"></datalist>
<div id="list"></div>
<p><button id="moregroups"></button></p>
<button class="save" id="save">حفظ الأسماء</button>
</main>
<script>
const GROUPS = __GROUPS__;
let KNOWN = __KNOWN__;
const list = document.getElementById("list"), dl = document.getElementById("names"), moreGroups = document.getElementById("moregroups");
const no = new Set();
const splits = [];
GROUPS.forEach(g => { g.rej = []; });
// Move the excluded faces of card i into a new unnamed card right after it.
function split(i) {
  const g = GROUPS[i], out = g.faces.filter(f => no.has(f));
  if (!out.length || out.length === g.faces.length) return false;
  g.faces = g.faces.filter(f => !no.has(f)); g.rej = g.rej.concat(out); out.forEach(f => no.delete(f));
  GROUPS.splice(i + 1, 0, {name: "", faces: out, rej: []}); splits.push([i, out]);
  return true;
}
// Autosave: names, excluded faces and new cards stay in this browser while the groups are the same.
const KEY = "hdd-faces-__KEY__";
try { const st = JSON.parse(localStorage.getItem(KEY) || "null");
  if (st) { st.splits.forEach(([i, fs]) => { fs.forEach(f => no.add(f)); split(i); });
    st.names.forEach((n, i) => { if (GROUPS[i]) GROUPS[i].name = n; }); no.clear(); st.no.forEach(f => no.add(f)); } } catch (e) {}
function keep() { try { localStorage.setItem(KEY, JSON.stringify({names: GROUPS.map(g => g.name), no: [...no], splits}));
  document.getElementById("auto").textContent = "✓ محفوظ تلقائيًا"; } catch (e) {} }
function names() { const s = new Set(KNOWN); GROUPS.forEach(g => { if (g.name.trim()) s.add(g.name.trim()); });
  dl.innerHTML = ""; [...s].sort().forEach(n => { const o = document.createElement("option"); o.value = n; dl.appendChild(o); }); }
function img(fid) { const i = document.createElement("img"); i.loading = "lazy"; i.src = "thumbs/" + Math.floor(fid / 1000) + "/" + fid + ".jpg";
  i.dataset.f = fid; if (no.has(fid)) i.className = "no";
  i.onerror = () => { if (!i.dataset.r) { i.dataset.r = 1; setTimeout(() => { i.src = i.src + "?r"; }, 800); } };   // slow drive: try once more
  return i; }
let shown = 0;
function numbers() {
  [...list.children].forEach((c, i) => { c.querySelector("b").textContent = "مجموعة " + (i + 1); });
  document.getElementById("count").textContent = GROUPS.length.toLocaleString() + " مجموعة، المعروض منها " + shown.toLocaleString();
  moreGroups.hidden = shown >= GROUPS.length;
  moreGroups.textContent = "عرض مجموعات أخرى (بقي " + (GROUPS.length - shown).toLocaleString() + ")";
}
function card(g) {
  const c = document.createElement("div"); c.className = "card" + (g.name ? " named" : "");
  c.innerHTML = `<div class="head"><b></b><input list="names" placeholder="اسم الشخص..." size="22"><span class="muted"></span>
    <button class="split">انقل المستبعدين إلى بطاقة جديدة</button></div><div class="grid"></div><button class="more"></button>`;
  const inp = c.querySelector("input"), grid = c.querySelector(".grid"), more = c.querySelector(".more"),
        info = c.querySelector(".muted"), sp = c.querySelector(".split");
  let n = 0;
  function counts() {
    info.textContent = g.faces.length.toLocaleString() + " وجه، المعروض منها " + n.toLocaleString();
    sp.hidden = !g.faces.some(f => no.has(f));
    more.hidden = n >= g.faces.length;
    more.textContent = "عرض وجوه أخرى (بقي " + (g.faces.length - n).toLocaleString() + ")";
  }
  function add(k) { g.faces.slice(n, n + k).forEach(f => grid.appendChild(img(f))); n = Math.min(g.faces.length, n + k); counts(); }
  inp.value = g.name;
  inp.addEventListener("input", () => { g.name = inp.value.trim(); c.className = "card" + (g.name ? " named" : ""); keep(); });
  inp.addEventListener("change", names);
  more.addEventListener("click", () => add(__MORE__));
  grid.addEventListener("click", e => { const f = e.target.dataset.f; if (f === undefined) return;
    const x = Number(f); if (no.has(x)) { no.delete(x); e.target.className = ""; } else { no.add(x); e.target.className = "no"; }
    counts(); keep(); });
  sp.addEventListener("click", () => {
    const i = [...list.children].indexOf(c);
    if (!split(i)) return;
    grid.innerHTML = ""; const had = n; n = 0; add(had);
    const fresh = card(GROUPS[i + 1]); c.after(fresh); shown++; numbers(); keep();
  });
  add(__SHOW__);
  return c;
}
function showGroups() { GROUPS.slice(shown, shown + __BATCH__).forEach(g => list.appendChild(card(g))); shown = list.children.length; numbers(); }
moreGroups.addEventListener("click", showGroups);
showGroups();
names();
document.getElementById("save").addEventListener("click", () => {
  const esc = v => '"' + String(v).replace(/"/g, '""') + '"';
  const lines = ["Name,Faces,NotThisPerson"];
  GROUPS.forEach(g => { if (g.name.trim()) lines.push(esc(g.name.trim()) + "," + esc(g.faces.filter(f => !no.has(f)).join(" ")) +
    "," + esc(g.rej.concat(g.faces.filter(f => no.has(f))).join(" "))); });
  const blob = new Blob(["\\ufeff" + lines.join("\\r\\n")], {type: "text/csv"});
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "face-names.csv"; a.click();
  document.getElementById("saved").textContent = "✓ حُفظت في مجلد التنزيلات (Downloads). يمكنك إغلاق الصفحة.";
});
</script></body></html>
"""


def page(org, open_it=True):
    db = DB(org)
    people = load_people(org)
    E = db.matrix()
    named = {f for p in people.values() for f in p["pos"]}
    ids = np.array([i for i in live_faces(db) if int(i) not in named], np.int64)
    ids = ids[np.argsort([-db.face_area[i] for i in ids], kind="stable")] if len(ids) else ids   # big, clear faces seed the groups
    say(f"Grouping {len(ids)} faces...")
    groups = [g for g in group(E, ids) if len(g) >= MIN_GROUP] if len(ids) else []
    out = []
    for g in groups:
        name = ""
        if people:
            cent = E[g].mean(axis=0)
            cent /= np.linalg.norm(cent) + 1e-9
            pn, best, s1, s2 = person_scores(E, people, cent[None])
            if best[0] >= 0 and s1[0] >= MATCH and s1[0] - s2[0] >= MARGIN:
                name = pn[best[0]]
        out.append({"name": name, "faces": g})
    key = hashlib.sha1(json.dumps([g["faces"] for g in out]).encode()).hexdigest()[:16]   # same groups -> same autosave
    html_page = (PAGE.replace("__KEY__", key).replace("__GROUPS__", json.dumps(out, ensure_ascii=False).replace("</", "<\\/"))
                     .replace("__KNOWN__", json.dumps(sorted(people), ensure_ascii=False).replace("</", "<\\/"))
                     .replace("__MORE__", str(MORE)).replace("__BATCH__", str(BATCH)).replace("__SHOW__", str(SHOW)))
    path = os.path.join(db.dir, "names.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html_page)
    say(f"Naming page: {len(out)} groups ({sum(1 for g in out if g['name'])} with a suggested name).")
    if open_it:
        webbrowser.open("file:///" + path.replace("\\", "/"))


def safe_name(n):
    n = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in n).strip().rstrip(". ")
    return n[:80]


def apply_names(org, csv_path):
    total = len(DB(org).emb)
    people = load_people(org)
    lower = {n.lower(): n for n in people}
    added = 0
    csv.field_size_limit(100_000_000)   # a big group lists many thousands of faces in one cell
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if rows and "Faces" not in rows[0]:
        raise SystemExit("This names file comes from an older page. Save the names again from the new page.")
    for r in rows:
        name = safe_name(r.get("Name", ""))
        if not name:
            continue
        name = lower.setdefault(name.lower(), name)
        p = people.setdefault(name, {"pos": [], "neg": []})
        bad = {int(x) for x in (r.get("NotThisPerson") or "").split()}
        good = [x for x in map(int, (r.get("Faces") or "").split()) if 0 <= x < total and x not in bad]
        for other in people.values():   # a face belongs to one person: the latest naming wins
            if other is not p:
                gs = set(good)
                other["pos"] = [x for x in other["pos"] if x not in gs]
        p["pos"] = sorted(set(p["pos"]) | set(good))
        p["neg"] = sorted((set(p["neg"]) | bad) - set(p["pos"]))
        added += len(good)
    save_people(org, people)
    say(f"Names saved: {len(people)} people, {added} newly named faces.")


# ---------------------------------------------------------------- plan and move
def people_root(org):
    return os.path.join(org, "Images", "People")


def under(path, folder):
    return os.path.normcase(path).startswith(os.path.normcase(folder.rstrip("\\/") + os.sep))


def next_unknown(unknown):
    """Numbering continues after earlier runs, so two different people never share a folder."""
    top = 0
    for tier in [t for _, t in TIERS]:
        d = os.path.join(unknown, tier)
        for n in os.listdir(d) if os.path.isdir(d) else []:
            if n.startswith("Person-") and n[7:].isdigit():
                top = max(top, int(n[7:]))
    return top + 1


def unknown_rows(db, photos, unknown):
    """photos: {path: [face ids]} with nobody named. Each goes to the folder of its biggest face's group."""
    main = {p: max(fids, key=lambda i: db.face_area[i]) for p, fids in photos.items()}
    ids = np.array(sorted(main.values(), key=lambda i: -db.face_area[i]), np.int64)
    if not len(ids):
        return [], {}
    path_of = {fid: p for p, fid in main.items()}
    rows, stats, number = [], {}, next_unknown(unknown)
    for g in group(db.matrix(), ids):
        tier = next((t for least, t in TIERS if len(g) >= least), "single")
        folder = os.path.join(unknown, tier)
        if tier != "single":
            folder = os.path.join(folder, f"Person-{number:04d}")
            number += 1
        for fid in g:
            p = path_of[fid]
            rows.append((p, os.path.join(folder, os.path.basename(p)), "move"))
        st = stats.setdefault(tier, [0, 0])
        st[0] += 1
        st[1] += len(g)
    return rows, stats


def make_plan(root, org, group_mode, sort_unknown=False):
    db = DB(org)
    people = load_people(org)
    if not people:
        raise SystemExit("No names yet. Name the people on the page first.")
    who = assign(db, people)
    proot = people_root(org)
    person_dirs = {os.path.normcase(os.path.join(proot, n)) for n in people}
    prefix = os.path.normcase(root.rstrip("\\/") + os.sep)
    rows, counts, others = [], {}, 0
    unknown = os.path.join(proot, UNKNOWN)
    # When the searched folder holds Images\People, only unnamed photos from there are set aside:
    # a face on an ID scan in Documents or in a screenshot stays where it is.
    unknown_from = proot if under(proot, root) else root
    strangers = {}
    for path, (_, _, fids) in db.files.items():
        if not fids or not os.path.normcase(path).startswith(prefix) or not os.path.exists(path):
            continue
        if os.path.normcase(os.path.dirname(path)) in person_dirs:
            continue   # already in a person's folder: leave it
        found = {}
        for fid in fids:
            n = who.get(fid)
            if n:
                found[n] = max(found.get(n, 0), db.face_area[fid])
        if not found:
            if sort_unknown and under(path, unknown_from) and not under(path, unknown):
                strangers[path] = fids
            elif not under(path, unknown):
                others += 1
            continue
        order = sorted(found, key=found.get, reverse=True)
        name = os.path.basename(path)
        rows.append((path, os.path.join(proot, order[0], name), "move"))
        counts.setdefault(order[0], [0, 0])[0] += 1
        if group_mode == "copy":
            for n in order[1:]:
                rows.append((path, os.path.join(proot, n, name), "copy"))
                counts.setdefault(n, [0, 0])[1] += 1
    extra, stats = unknown_rows(db, strangers, unknown)
    rows += extra
    out = os.path.join(db.dir, "move-plan.csv")
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Source", "Destination", "Kind"])
        # copies first: they read the original before it moves
        w.writerows([r for r in rows if r[2] == "copy"] + [r for r in rows if r[2] == "move"])
    say("")
    say("=== What will happen ===")
    for n in sorted(counts, key=lambda n: -sum(counts[n])):
        m, c = counts[n]
        say(f"{n}: {m} photos to move" + (f" + {c} copies of group photos" if c else ""))
    if sort_unknown:
        say(f"People you did not name, moved to {unknown}:")
        for tier in [t for _, t in TIERS] + ["single"]:
            if tier in stats:
                folders, n = stats[tier]
                what = "photos in one shared folder" if tier == "single" else f"photos in {folders} folders"
                say(f"  {tier}: {n} {what}")
    say(f"Photos with only unnamed faces that stay where they are: {others}")
    say(f"Total: {sum(1 for r in rows if r[2] == 'move')} photos move to {proot}")


def unique(dest):
    if not os.path.exists(dest):
        return dest
    stem, ext = os.path.splitext(dest)
    i = 1
    while os.path.exists(f"{stem} ({i}){ext}"):
        i += 1
    return f"{stem} ({i}){ext}"


def execute(org):
    db = DB(org)
    with open(os.path.join(db.dir, "move-plan.csv"), encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    undo_dir = os.path.join(org, "_undo")
    os.makedirs(undo_dir, exist_ok=True)
    log_path = os.path.join(undo_dir, time.strftime("move-log-%Y%m%d-%H%M%S-faces.csv"))
    moved = copied = failed = 0
    with open(log_path, "w", encoding="utf-8-sig", newline="") as lf:
        log = csv.writer(lf, quoting=csv.QUOTE_ALL)
        log.writerow(["Source", "Destination", "Kind"])
        for r in rows:
            src = r["Source"]
            try:
                if not os.path.exists(src):
                    failed += 1
                    continue
                dest = unique(r["Destination"])
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if r["Kind"] == "copy":
                    shutil.copy2(src, dest)
                    copied += 1
                else:
                    shutil.move(src, dest)
                    if src in db.files:
                        db.files[dest] = db.files.pop(src)
                        for fid in db.files[dest][2]:
                            db.face_path[fid] = dest
                    moved += 1
                log.writerow([src, dest, r["Kind"]])
                lf.flush()
            except (OSError, UnicodeEncodeError):
                failed += 1
    db.save()
    say(f"Moved {moved} photos, copied {copied}, failed {failed}.")
    say(f"Undo log: {log_path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--page", action="store_true")
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--names", help="face-names.csv saved from the naming page")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--group", choices=["main", "copy"], default="main",
                    help="photo with several named people: only to the biggest face's person, or a copy to each")
    ap.add_argument("--unknown", action="store_true",
                    help="also move people you did not name to Images\\People\\_Unknown, one folder each")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--root", help="folder whose photos to search")
    ap.add_argument("--dest", help="the Organized folder (default: <root>\\Organized)")
    args = ap.parse_args()
    if args.download:
        return download()
    root = os.path.abspath(args.root) if args.root else None
    if not args.dest and not root:
        ap.error("--dest or --root is required")
    org = os.path.abspath(args.dest) if args.dest else os.path.join(root, "Organized")
    if args.scan:
        scan(root, org)
    if args.page:
        page(org, not args.no_open)
    if args.names:
        apply_names(org, args.names)
    if args.plan:
        make_plan(root, org, args.group, args.unknown)
    if args.execute:
        execute(org)


if __name__ == "__main__":
    sys.exit(main())
