"""Gera search.sqlite e cameras.sqlite (docs/DATA_SCHEMAS.md). Uso: build-search-cameras.py in.pbf out_dir region_id osm_date"""
import sys, os, re, math, sqlite3, datetime
import osmium

pbf, out, rid, osm_date = sys.argv[1:5]
NOW = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
CARD = {"N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5, "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5,
        "S": 180, "SSW": 202.5, "SW": 225, "WSW": 247.5, "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5}
PLACE = {"city": "city", "town": "city", "village": "city", "hamlet": "city", "suburb": "suburb", "neighbourhood": "suburb", "quarter": "suburb"}
AMEN = {"fuel": "fuel", "hospital": "hospital", "clinic": "hospital", "restaurant": "restaurant", "fast_food": "restaurant",
        "cafe": "restaurant", "bar": "restaurant", "parking": "parking"}
SHOP = {"car_repair": "repair", "motorcycle": "repair", "motorcycle_repair": "repair", "tyres": "repair", "car_parts": "repair"}

def direction(v):
    if not v: return None
    v = v.strip()
    try: return float(v.replace(",", ".")) % 360
    except ValueError: return CARD.get(v.upper())

def num(v):
    m = re.fullmatch(r"\s*(\d+)\s*(km/h)?\s*", v or "")
    return int(m.group(1)) if m else None

# Radar de trecho: relação type=enforcement + enforcement=average_speed com nós "from" e "to".
# Passada só de relações (o pyosmium não decodifica nós nem ways nela); as coordenadas vêm na passada principal.
class R(osmium.SimpleHandler):
    def __init__(s):
        super().__init__(); s.secs = []
    def relation(s, r):
        t = r.tags
        if t.get("type") != "enforcement" or t.get("enforcement") != "average_speed": return
        fr = [m.ref for m in r.members if m.type == "n" and m.role == "from"]
        to = [m.ref for m in r.members if m.type == "n" and m.role == "to"]
        if fr and to: s.secs.append((fr[0], to[0], num(t.get("maxspeed")), f"r{r.id}"))

rel = R(); rel.apply_file(pbf)
need = {n for f, t, _, _ in rel.secs for n in (f, t)}
# Lombada e afins (só nós; traffic_calming em way fica de fora).
BUMP = ("bump", "hump", "table", "cushion", "yes")

class H(osmium.SimpleHandler):
    def __init__(s):
        super().__init__(); s.places = []; s.streets = []; s.rows = []; s.cams = []; s.hz = []; s.loc = {}
    def _c(s, nodes):
        pts = [(n.lat, n.lon) for n in nodes if n.location.valid()]
        if not pts: return None
        return pts[len(pts) // 2]  # shortcut: no nó do meio da way, não centroide; ok p/ busca
    def node(s, n):
        t = n.tags
        if not n.location.valid(): return
        if n.id in need: s.loc[n.id] = (n.location.lat, n.location.lon)
        hz = "bump" if t.get("traffic_calming") in BUMP else "level_crossing" if t.get("railway") == "level_crossing" else None
        if hz: s.hz.append((n.location.lat, n.location.lon, hz, f"n{n.id}"))
        enf = t.get("enforcement")
        if t.get("highway") == "speed_camera" or enf in ("maxspeed", "traffic_signals", "average_speed"):
            if enf == "traffic_signals": k = "red_light"
            elif enf == "average_speed": k = "section"
            elif t.get("highway") == "speed_camera" or enf == "maxspeed": k = "fixed_speed"
            else: k = "other"
            s.cams.append((n.location.lat, n.location.lon, direction(t.get("direction") or t.get("camera:direction")),
                           num(t.get("maxspeed")), k, f"n{n.id}"))
        pl = t.get("place")
        if pl in PLACE and t.get("name"):
            s.places.append((PLACE[pl], "n", n.id, t["name"], n.location.lat, n.location.lon, pl))
            return
        s.poi("n", n.id, t, n.location.lat, n.location.lon)
    def way(s, w):
        t = w.tags
        c = s._c(w.nodes)
        if not c: return
        if t.get("highway") and t.get("name"):
            s.streets.append((t["name"], c[0], c[1], w.id, t.get("addr:city")))
        elif t.get("place") in PLACE and t.get("name"):
            s.places.append((PLACE[t["place"]], "w", w.id, t["name"], c[0], c[1], t["place"]))
        else:
            s.poi("w", w.id, t, c[0], c[1])
    def poi(s, ot, oid, t, lat, lon):
        hn, st = t.get("addr:housenumber"), t.get("addr:street")
        am = t.get("amenity"); name = t.get("name")
        kind = AMEN.get(am) or SHOP.get(t.get("shop")) or ("tourism" if t.get("tourism") in ("attraction", "museum", "viewpoint", "hotel", "hostel", "motel", "camp_site", "information") else None)
        # Escritórios, prédios e helipontos com nome também ("Fundação Bradesco Núcleo Alphaville").
        if kind is None and (am or t.get("shop") or t.get("tourism") or t.get("office") or t.get("aeroway") or (name and t.get("building"))): kind = "poi"
        # Nomes alternativos e marca também acham o lugar: "Bajaj Butantã" -> "Carrera Butantã" (brand=Bajaj).
        # Sem operator: costuma ser genérico (prefeitura, concessionária) e casaria com dezenas de POIs. dict: sem repetir.
        alt = "; ".join(dict.fromkeys(v for v in (t.get("alt_name"), t.get("brand"), t.get("short_name"), t.get("old_name")) if v and v != name)) or None
        if name and kind:
            s.rows.append((ot, oid, kind, name, st, hn, t.get("addr:suburb"), t.get("addr:city"), t.get("addr:state"), t.get("addr:postcode"), lat, lon, alt))
        elif hn and st:
            s.rows.append((ot, oid, "address", f"{st}, {hn}", st, hn, t.get("addr:suburb"), t.get("addr:city"), t.get("addr:state"), t.get("addr:postcode"), lat, lon, None))

h = H(); h.apply_file(pbf, locations=True, idx="flex_mem")
towns = [p for p in h.places if p[6] in ("city", "town", "village", "hamlet")]
def nearest(lat, lon):
    if not towns: return None
    # shortcut: cidade = place=city/town/village mais próximo (sem polígono admin); trocar por boundary se precisar de exatidão
    return min(towns, key=lambda p: (p[4] - lat) ** 2 + ((p[5] - lon) * math.cos(math.radians(lat))) ** 2)[3]

def fresh(path):
    for e in ("", "-wal", "-shm", "-journal"):
        if os.path.exists(path + e): os.remove(path + e)
    d = sqlite3.connect(path); d.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    d.executemany("INSERT INTO meta VALUES (?,?)", [("osm_date", osm_date), ("region_id", rid), ("schema_version", "1")]); return d

# search
d = fresh(os.path.join(out, "search.sqlite"))
d.execute("""CREATE TABLE places (id INTEGER PRIMARY KEY, osm_type TEXT NOT NULL, osm_id INTEGER NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
  street TEXT, housenumber TEXT, suburb TEXT, city TEXT, state TEXT, postcode TEXT, lat REAL NOT NULL, lon REAL NOT NULL, alt TEXT)""")
d.execute("""CREATE VIRTUAL TABLE places_fts USING fts5(name, street, suburb, city, postcode, alt,
  content='places', content_rowid='id', tokenize='unicode61 remove_diacritics 2')""")
I = "INSERT INTO places(osm_type,osm_id,kind,name,street,housenumber,suburb,city,state,postcode,lat,lon,alt) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"
d.executemany(I, [(ot, i, k, n, None, None, None, None, None, None, la, lo, None) for k, ot, i, n, la, lo, _ in h.places])
seen = set(); st_rows = []
for name, la, lo, wid, ac in h.streets:
    city = ac or nearest(la, lo)
    if (name, city) in seen: continue
    seen.add((name, city)); st_rows.append(("w", wid, "street", name, name, None, None, city, None, None, la, lo, None))
d.executemany(I, st_rows)
d.executemany(I, h.rows)
d.execute("INSERT INTO places_fts(places_fts) VALUES('rebuild')"); d.commit(); d.execute("VACUUM"); d.close()

# cameras
d = fresh(os.path.join(out, "cameras.sqlite"))
d.execute("""CREATE TABLE cameras (id INTEGER PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL, direction_deg REAL, maxspeed_kmh INTEGER,
  kind TEXT NOT NULL, source TEXT NOT NULL, source_ref TEXT, verified INTEGER NOT NULL, updated_at TEXT NOT NULL)""")
d.execute("CREATE VIRTUAL TABLE cameras_rtree USING rtree(id, min_lat, max_lat, min_lon, max_lon)")
for la, lo, dr, ms, k, ref in h.cams:
    cur = d.execute("INSERT INTO cameras(lat,lon,direction_deg,maxspeed_kmh,kind,source,source_ref,verified,updated_at) VALUES (?,?,?,?,?,'osm',?,0,?)", (la, lo, dr, ms, k, ref, NOW))
    d.execute("INSERT INTO cameras_rtree VALUES (?,?,?,?,?)", (cur.lastrowid, la, la, lo, lo))
d.execute("CREATE TABLE hazards (id INTEGER PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL, kind TEXT NOT NULL, source_ref TEXT)")
d.execute("CREATE VIRTUAL TABLE hazards_rtree USING rtree(id, min_lat, max_lat, min_lon, max_lon)")
for la, lo, k, ref in h.hz:
    cur = d.execute("INSERT INTO hazards(lat,lon,kind,source_ref) VALUES (?,?,?,?)", (la, lo, k, ref))
    d.execute("INSERT INTO hazards_rtree VALUES (?,?,?,?,?)", (cur.lastrowid, la, la, lo, lo))
d.execute("""CREATE TABLE sections (id INTEGER PRIMARY KEY, from_lat REAL NOT NULL, from_lon REAL NOT NULL,
  to_lat REAL NOT NULL, to_lon REAL NOT NULL, maxspeed_kmh INTEGER, source_ref TEXT)""")
d.execute("CREATE VIRTUAL TABLE sections_rtree USING rtree(id, min_lat, max_lat, min_lon, max_lon)")  # ponto de início
for f, t, ms, ref in rel.secs:
    if f not in h.loc or t not in h.loc: continue  # nó fora do recorte da região
    (fa, fo), (ta, to) = h.loc[f], h.loc[t]
    cur = d.execute("INSERT INTO sections(from_lat,from_lon,to_lat,to_lon,maxspeed_kmh,source_ref) VALUES (?,?,?,?,?,?)", (fa, fo, ta, to, ms, ref))
    d.execute("INSERT INTO sections_rtree VALUES (?,?,?,?,?)", (cur.lastrowid, fa, fa, fo, fo))
print(f"hazards: {len(h.hz)}, sections: {len(rel.secs)}")
d.commit(); d.execute("VACUUM"); d.close()
