"""Нарезка расписания Минтранса: по районам (Центр, Север, Юг) и по дням, в маленький файл для телефона."""
import zipfile, csv, io, sys, gzip, struct, datetime, json, os

ZIP = sys.argv[1]; OUT = sys.argv[2]; DAYS = int(sys.argv[3]) if len(sys.argv) > 3 else 7
REGIONS = {  # как в приложении (OfflineMaps.BOX)
    'merkaz': (31.70, 34.55, 32.40, 35.10),
    'tsafon': (32.40, 34.80, 33.35, 35.90),
    'darom':  (29.45, 34.20, 31.70, 35.50),
}
WD = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
z = zipfile.ZipFile(ZIP)
def rd(n): return csv.reader(io.TextIOWrapper(z.open(n), encoding='utf-8-sig'))
def vint(n, b):
    while True:
        x = n & 127; n >>= 7
        if n: b.append(x | 128)
        else: b.append(x); return
def vstr(s, b): e = s.encode(); vint(len(e), b); b += e

r = rd('calendar.txt'); h = next(r); cal = [dict(zip(h, row)) for row in r]
extra = {}
if 'calendar_dates.txt' in z.namelist():
    r = rd('calendar_dates.txt'); h = next(r)
    for row in r:
        d = dict(zip(h, row)); extra.setdefault(d['date'], []).append((d['service_id'], d['exception_type']))
r = rd('stops.txt'); h = next(r); stops = {}
for row in r: stops[row[0]] = (row[1], row[2], float(row[4]), float(row[5]))
r = rd('routes.txt'); h = next(r); rinfo = {}
for row in r: rinfo[row[0]] = (int(row[1] or 0), row[2], row[3], int(row[5] or 3))
r = rd('trips.txt'); h = next(r); trip_route = {}; trip_srv = {}; trip_shape = {}
for row in r: trip_route[row[2]] = row[0]; trip_srv[row[2]] = row[1]; trip_shape[row[2]] = int(row[5] or 0)

today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=2))).date()
days = [today + datetime.timedelta(d) for d in range(DAYS)]
active = {}
for d in days:
    ds = d.strftime('%Y%m%d'); s = set()
    for c in cal:
        if c[WD[d.weekday()]] == '1' and c['start_date'] <= ds <= c['end_date']: s.add(c['service_id'])
    for sid, t in extra.get(ds, []):
        if t == '1': s.add(sid)
        else: s.discard(sid)
    active[ds] = s
anyact = set().union(*active.values())

# все рейсы, которые ходят хоть в один из дней, читаем один раз
r = rd('stop_times.txt'); h = next(r)
trips = {}; cur = None; seq = []
for row in r:
    tid = row[0]
    if tid != cur:
        if cur is not None and seq: trips[cur] = seq
        cur = tid; seq = []
    if trip_srv.get(tid) not in anyact: continue
    hh, mm, ss = row[2].split(':')
    fl = (int(row[5] or 0) & 3) | ((int(row[6] or 0) & 3) << 2)
    seq.append((row[3], int(hh) * 3600 + int(mm) * 60 + int(ss), fl))
if cur is not None and seq: trips[cur] = seq

os.makedirs(OUT, exist_ok=True)
index = {'made': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'files': {}}
for reg, box in REGIONS.items():
    inbox = {k for k, v in stops.items() if box[0] <= v[2] <= box[2] and box[1] <= v[3] <= box[3]}
    touch = {t for t, v in trips.items() if any(s in inbox for s, _, _ in v)}
    for d in days:
        ds = d.strftime('%Y%m%d')
        out = {t: trips[t] for t in touch if trip_srv[t] in active[ds]}
        used = sorted({s for v in out.values() for s, _, _ in v}); si = {s: i for i, s in enumerate(used)}
        routes = sorted({trip_route[t] for t in out}); ri = {x: i for i, x in enumerate(routes)}
        b = bytearray(b'HB2'); vint(int(ds), b)   # HB2: у каждого рейса — номер линии на карте (shape)
        vint(len(used), b)
        for s in used:
            code, name, la, lo = stops[s]
            vint(int(code or 0), b); b += struct.pack('<ii', int(la * 1e5), int(lo * 1e5)); vstr(name, b)
        vint(len(routes), b)
        for x in routes:
            op, sh, lng, ty = rinfo[x]; vint(int(x), b); vint(op, b); vint(ty, b); vstr(sh, b); vstr(lng, b)
        vint(len(out), b)
        for t, v in sorted(out.items(), key=lambda kv: (ri[trip_route[kv[0]]], kv[1][0][1])):
            vint(ri[trip_route[t]], b); vint(trip_shape.get(t, 0), b); vint(len(v), b); prev = 0; pt = 0
            for s, tm, fl in v:
                dd = si[s] - prev; vint(dd * 2 if dd >= 0 else -dd * 2 - 1, b); prev = si[s]
                vint(max(0, tm - pt), b); pt = tm; vint(fl, b)
        name = f'{reg}-{ds}.hb.gz'
        g = gzip.compress(bytes(b), 9)
        open(os.path.join(OUT, name), 'wb').write(g)
        index['files'][name] = len(g)
        print(name, len(out), 'рейсов', round(len(g) / 1e6, 2), 'МБ', flush=True)
# линии маршрутов на карте (официальные, от Минтранса): по району, упрощённые до ~6 м
def dp(a, eps=0.00006):
    if len(a) < 3: return a
    res = [False] * len(a); res[0] = res[-1] = True; st = [(0, len(a) - 1)]
    while st:
        i, j = st.pop(); (x1, y1), (x2, y2) = a[i], a[j]; best = -1; bk = -1
        dx, dy = x2 - x1, y2 - y1; L = dx * dx + dy * dy
        for k in range(i + 1, j):
            x, y = a[k]
            if L == 0: d = (x - x1) ** 2 + (y - y1) ** 2
            else:
                t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / L)); d = (x1 + t * dx - x) ** 2 + (y1 + t * dy - y) ** 2
            if d > best: best = d; bk = k
        if best > eps * eps: res[bk] = True; st += [(i, bk), (bk, j)]
    return [p for p, f in zip(a, res) if f]
need = {}
for reg, box in REGIONS.items():
    inbox = {k for k, v in stops.items() if box[0] <= v[2] <= box[2] and box[1] <= v[3] <= box[3]}
    need[reg] = {trip_shape[t] for t, v in trips.items() if trip_shape.get(t) and any(s in inbox for s, _, _ in v)}
allneed = set().union(*need.values())
shapes = {}; r = rd('shapes.txt'); h = next(r); cur = None; arr = []
for row in r:
    sid = int(row[0])
    if sid != cur:
        if cur in allneed: shapes[cur] = arr
        cur = sid; arr = []
    if sid in allneed: arr.append((float(row[1]), float(row[2])))
if cur in allneed: shapes[cur] = arr
for reg in REGIONS:
    b = bytearray(b'HS1'); ids = sorted(need[reg] & shapes.keys()); vint(len(ids), b)
    for sid in ids:
        pts = dp(shapes[sid]); vint(sid, b); vint(len(pts), b); pla = plo = 0
        for la, lo in pts:
            x = int(round(la * 1e5)); y = int(round(lo * 1e5)); d1 = x - pla; d2 = y - plo; pla, plo = x, y
            vint(d1 * 2 if d1 >= 0 else -d1 * 2 - 1, b); vint(d2 * 2 if d2 >= 0 else -d2 * 2 - 1, b)
    name = f'{reg}-shapes.hb.gz'; g = gzip.compress(bytes(b), 9)
    open(os.path.join(OUT, name), 'wb').write(g); index['files'][name] = len(g)
    print(name, len(ids), 'линий', round(len(g) / 1e6, 2), 'МБ', flush=True)
json.dump(index, open(os.path.join(OUT, 'index.json'), 'w'), indent=1)
