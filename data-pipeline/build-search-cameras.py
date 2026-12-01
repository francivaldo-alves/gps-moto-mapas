"""Gera search.sqlite e cameras.sqlite (este via build_cameras.py; docs/DATA_SCHEMAS.md). Uso: build-search-cameras.py in.pbf out_dir region_id osm_date"""
import sys, os, re, math, sqlite3, datetime
import osmium
import build_cameras

pbf, out, rid, osm_date = sys.argv[1:5]
PLACE = {"city": "city", "town": "city", "village": "city", "hamlet": "city", "suburb": "suburb", "neighbourhood": "suburb", "quarter": "suburb"}
AMEN = {"fuel": "fuel", "hospital": "hospital", "clinic": "hospital", "restaurant": "restaurant", "fast_food": "restaurant",
        "cafe": "restaurant", "bar": "restaurant", "parking": "parking"}
SHOP = {"car_repair": "repair", "motorcycle": "repair", "motorcycle_repair": "repair", "tyres": "repair", "car_parts": "repair"}

class H(osmium.SimpleHandler):
    def __init__(s):
        super().__init__(); s.places = []; s.streets = []; s.rows = []
    def _c(s, nodes):
        pts = [(n.lat, n.lon) for n in nodes if n.location.valid()]
        if not pts: return None
        return pts[len(pts) // 2]  # shortcut: no nó do meio da way, não centroide; ok p/ busca
    def node(s, n):
        t = n.tags
        if not n.location.valid(): return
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
build_cameras.write(os.path.join(out, "cameras.sqlite"), rid, osm_date, *build_cameras.extract(pbf))
