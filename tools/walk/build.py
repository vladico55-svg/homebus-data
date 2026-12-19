"""
Пешеходная сеть Израиля для приложения «Домой на автобусе».

Из OpenStreetMap берём всё, где можно идти пешком (тротуары, дорожки, переходы, улицы),
убираем шоссе и закрытые места, склеиваем в граф (узлы — перекрёстки, рёбра — участки улиц)
и раскладываем по квадратам ~5×5 км. Всё в одном файле walk.bin:
  заголовок + оглавление квадратов, дальше каждый квадрат отдельно сжат (deflate) —
  телефон читает оглавление и докачивает только нужные квадраты (HTTP Range), без интернета потом.

Формат WG1 (все целые — varint, со знаком — zigzag):
  "WG1" | cell(1e-6°) | lat0 | lon0 | nx | ny | nCells | [ix iy off len] * nCells   (оглавление, само сжато deflate)
  квадрат: nNodes | [gid(Δ) lat(Δ) lon(Δ)] * n | nEdges | [u v len_dm cls nShape [dlat dlon](1e-5°, от u)] * e
Классы (cls): 0 тротуар/дорожка/пешеходная/переход, 1 тихая улица, 2 улица побольше, 3 большая улица, 4 лестница.
"""
import sys, math, struct, zlib, collections
import osmium

PBF = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else "walk.bin"
CELL = 0.05                       # градусов (~5×5.5 км)
LAT0, LON0, LAT1, LON1 = 29.40, 34.15, 33.40, 35.95

WALK = {
    "footway": 0, "pedestrian": 0, "path": 0, "living_street": 0, "crossing": 0, "corridor": 0, "platform": 0,
    "residential": 1, "service": 1, "unclassified": 1, "track": 1, "cycleway": 1, "road": 1,
    "tertiary": 2, "tertiary_link": 2,
    "secondary": 3, "secondary_link": 3, "primary": 3, "primary_link": 3,
    "steps": 4,
}

def walk_class(t):
    h = t.get("highway")
    if h is None:
        if t.get("railway") == "platform" or t.get("public_transport") == "platform": return 0
        return None
    foot = t.get("foot", "")
    if foot in ("no", "private", "discouraged") : return None
    if h in ("motorway", "motorway_link", "trunk", "trunk_link"):
        return 3 if foot in ("yes", "designated", "permissive") else None
    if h not in WALK: return None
    acc = t.get("access", "")
    if acc in ("no", "private") and foot not in ("yes", "designated", "permissive"): return None
    if t.get("area") == "yes" and h != "pedestrian": return None
    c = WALK[h]
    # есть тротуар у большой улицы — идти по ней приятнее
    if c >= 2 and t.get("sidewalk", "") in ("both", "left", "right", "yes", "separate"): c = 1 if c == 2 else 2
    if t.get("footway") == "sidewalk" or t.get("footway") == "crossing": c = 0
    return c

class Count(osmium.SimpleHandler):
    def __init__(s):
        super().__init__(); s.cnt = collections.Counter(); s.ways = 0
    def way(s, w):
        if walk_class(w.tags) is None: return
        s.ways += 1
        refs = [n.ref for n in w.nodes]
        for r in refs: s.cnt[r] += 1
        s.cnt[refs[0]] += 1; s.cnt[refs[-1]] += 1       # концы — всегда узлы

c = Count(); c.apply_file(PBF)
print("пеших путей:", c.ways, "точек:", len(c.cnt), flush=True)
cnt = c.cnt

gid = {}; nlat = []; nlon = []
edges = []                                            # (u, v, len_m, cls, [(lat,lon) промежуточные])

def node(ref, lat, lon):
    i = gid.get(ref)
    if i is None:
        i = len(nlat); gid[ref] = i; nlat.append(lat); nlon.append(lon)
    return i

def dist(a, b, c, d):
    k = math.cos(math.radians((a + c) / 2))
    return math.hypot((a - c) * 111320, (b - d) * 111320 * k)

def simplify(pts, tol=2.0):
    if len(pts) < 3: return pts
    a, b = pts[0], pts[-1]
    best, bi = -1, 0
    k = math.cos(math.radians(a[0]))
    ax, ay, bx, by = a[1] * k * 111320, a[0] * 111320, b[1] * k * 111320, b[0] * 111320
    for i in range(1, len(pts) - 1):
        px, py = pts[i][1] * k * 111320, pts[i][0] * 111320
        dx, dy = bx - ax, by - ay; L = dx * dx + dy * dy
        t = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
        d = math.hypot(px - ax - t * dx, py - ay - t * dy)
        if d > best: best, bi = d, i
    if best <= tol: return [a, b]
    return simplify(pts[:bi + 1], tol)[:-1] + simplify(pts[bi:], tol)

class Build(osmium.SimpleHandler):
    def way(s, w):
        cl = walk_class(w.tags)
        if cl is None: return
        pts = []
        for n in w.nodes:
            if not n.location.valid(): return
            pts.append((n.ref, n.location.lat, n.location.lon))
        if len(pts) < 2: return
        start = 0; acc = [(pts[0][1], pts[0][2])]; L = 0.0
        for i in range(1, len(pts)):
            L += dist(pts[i - 1][1], pts[i - 1][2], pts[i][1], pts[i][2])
            acc.append((pts[i][1], pts[i][2]))
            if cnt[pts[i][0]] > 1 or i == len(pts) - 1:
                a, b = pts[start], pts[i]
                if a[0] != b[0] or L > 1:
                    u = node(a[0], a[1], a[2]); v = node(b[0], b[1], b[2])
                    sh = simplify(acc)[1:-1]
                    edges.append((u, v, L, cl, sh))
                start = i; acc = [(pts[i][1], pts[i][2])]; L = 0.0

Build().apply_file(PBF, locations=True, idx="flex_mem")
print("узлов:", len(nlat), "участков:", len(edges), flush=True)

def cell_of(lat, lon):
    return int((lat - LAT0) / CELL), int((lon - LON0) / CELL)

cells = collections.defaultdict(list)
for ei, e in enumerate(edges):
    cu = cell_of(nlat[e[0]], nlon[e[0]]); cv = cell_of(nlat[e[1]], nlon[e[1]])
    cells[cu].append(ei)
    if cv != cu: cells[cv].append(ei)

def uv(x, out):
    while True:
        b = x & 0x7F; x >>= 7
        if x: out.append(b | 0x80)
        else: out.append(b); return
def zz(x, out): uv((x << 1) ^ (x >> 63), out)

E6 = 1e6
blobs = []; index = []
for (iy, ix), el in sorted(cells.items()):
    if iy < 0 or ix < 0: continue
    ns = sorted({n for ei in el for n in (edges[ei][0], edges[ei][1])})
    loc = {n: k for k, n in enumerate(ns)}
    b = bytearray()
    uv(len(ns), b)
    pg = pl = po = 0
    for n in ns:
        la = round(nlat[n] * E6); lo = round(nlon[n] * E6)
        zz(n - pg, b); zz(la - pl, b); zz(lo - po, b)
        pg, pl, po = n, la, lo
    uv(len(el), b)
    for ei in el:
        u, v, L, cl, sh = edges[ei]
        uv(loc[u], b); uv(loc[v], b); uv(int(round(L * 10)), b); b.append(cl); uv(len(sh), b)
        bl = round(nlat[u] * 1e5); bo = round(nlon[u] * 1e5)
        for (la, lo) in sh:
            a1 = round(la * 1e5); o1 = round(lo * 1e5)
            zz(a1 - bl, b); zz(o1 - bo, b); bl, bo = a1, o1
    blobs.append(zlib.compress(bytes(b), 9)); index.append((iy, ix))

nx = int((LON1 - LON0) / CELL) + 1; ny = int((LAT1 - LAT0) / CELL) + 1
hdr = bytearray()
uv(round(CELL * E6), hdr); uv(round(LAT0 * E6), hdr); uv(round(LON0 * E6), hdr); uv(nx, hdr); uv(ny, hdr)
uv(len(blobs), hdr)
# смещения — от начала данных (после оглавления)
off = 0
for (iy, ix), bl in zip(index, blobs):
    uv(iy, hdr); uv(ix, hdr); uv(off, hdr); uv(len(bl), hdr); off += len(bl)
hz = zlib.compress(bytes(hdr), 9)
with open(OUT, "wb") as f:
    f.write(b"WG1"); f.write(struct.pack(">I", len(hz))); f.write(hz)
    for bl in blobs: f.write(bl)
tot = 7 + len(hz) + off
print("квадратов:", len(blobs), "файл:", round(tot / 1e6, 1), "МБ, оглавление:", len(hz), "Б,",
      "квадрат в среднем:", round(off / max(1, len(blobs)) / 1e3, 1), "КБ, самый большой:", round(max(map(len, blobs)) / 1e3), "КБ", flush=True)
