"""Gera cameras.sqlite (radares, lombadas, radar de trecho; docs/DATA_SCHEMAS.md) de um PBF, para uma ou mais regiões.
Uso: build_cameras.py in.pbf osm_date id=saida.sqlite[@minlon,minlat,maxlon,maxlat] ...
Sem bbox: tudo do arquivo (PBF já recortado). Com bbox: recorta, então um PBF de macrorregião gera todas de uma vez.
Sem índice de posições (leituras filtradas do arquivo): cabe na memória até com o PBF do Sudeste.
"""
import sys, os, re, math, sqlite3, datetime
import osmium
from osmium.filter import IdFilter, KeyFilter

NOW = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
CARD = {"N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5, "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5,
        "S": 180, "SSW": 202.5, "SW": 225, "WSW": 247.5, "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5}
# Lombada e afins (só nós; traffic_calming=yes é genérico demais e gera falsos positivos).
BUMP = ("bump", "hump", "table", "cushion")
# Vias onde traffic_calming não deve gerar alerta de lombada para quem trafega em rodovia/via pública.
SKIP_BUMP_HIGHWAY = ("motorway", "motorway_link", "service", "footway", "cycleway", "path", "pedestrian", "track", "steps")

def direction(v):
    if not v: return None
    v = v.strip()
    try: return float(v.replace(",", ".")) % 360
    except ValueError: return CARD.get(v.upper())

def num(v):
    m = re.fullmatch(r"\s*(\d+)\s*(km/h)?\s*", v or "")
    return int(m.group(1)) if m else None

def bearing(la1, lo1, la2, lo2):
    p1, p2, dl = math.radians(la1), math.radians(la2), math.radians(lo2 - lo1)
    return math.degrees(math.atan2(math.sin(dl) * math.cos(p2), math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) % 360

def oneway(t):
    """1 = sentido do desenho da via, -1 = contrário, 0 = mão dupla."""
    o = t.get("oneway")
    if o in ("yes", "1", "true"): return 1
    if o == "-1": return -1
    if o == "no": return 0
    return 1 if t.get("highway") in ("motorway", "motorway_link", "trunk_link") or t.get("junction") == "roundabout" else 0

def extract(pbf):
    """(cams {nó: [lat, lon, dir, maxspeed, kind]}, hazards [(lat, lon, kind, ref)], sections [(fa, fo, ta, to, maxspeed, ref)])."""
    # Radar de trecho: relação type=enforcement + enforcement=average_speed com nós "from" e "to".
    secs = []
    for r in osmium.FileProcessor(pbf, osmium.osm.RELATION).with_filter(KeyFilter("enforcement")):
        t = r.tags
        if t.get("type") != "enforcement" or t.get("enforcement") != "average_speed": continue
        fr = [m.ref for m in r.members if m.type == "n" and m.role == "from"]
        to = [m.ref for m in r.members if m.type == "n" and m.role == "to"]
        if fr and to: secs.append((fr[0], to[0], num(t.get("maxspeed")), f"r{r.id}"))
    need = {n for f, t, _, _ in secs for n in (f, t)}

    cams, hz_nodes, loc = {}, {}, {}
    for n in osmium.FileProcessor(pbf, osmium.osm.NODE).with_filter(KeyFilter("highway", "enforcement", "traffic_calming", "railway")):
        if not n.location.valid(): continue
        t, la, lo = n.tags, n.location.lat, n.location.lon
        k = "bump" if t.get("traffic_calming") in BUMP else "level_crossing" if t.get("railway") == "level_crossing" else None
        if k: hz_nodes[n.id] = (la, lo, k, f"n{n.id}")
        enf = t.get("enforcement")
        if t.get("highway") == "speed_camera" or enf in ("maxspeed", "traffic_signals", "average_speed"):
            kind = "red_light" if enf == "traffic_signals" else "section" if enf == "average_speed" else "fixed_speed"
            cams[n.id] = [la, lo, direction(t.get("direction") or t.get("camera:direction")), num(t.get("maxspeed")), kind]
    # Nós de radar de trecho costumam não ter tag: lidos à parte, só pelo id.
    if need:
        for n in osmium.FileProcessor(pbf, osmium.osm.NODE).with_filter(IdFilter(need)):
            if n.location.valid(): loc[n.id] = (n.location.lat, n.location.lon)

    # Radar sobre via de mão única: o sentido vem da via (o OSM quase nunca traz direction). Sem isso a pista
    # contrária de rodovia duplicada, a ~20 m, avisava. Vale mais que o direction do nó, de semântica ambígua.
    # Também filtra lombadas (bump) para manter só as que pertencem a vias transitáveis (exclui service, estacionamento, motorway).
    nb = {}
    valid_bumps = set()
    if cams or hz_nodes:
        for w in osmium.FileProcessor(pbf, osmium.osm.WAY).with_filter(KeyFilter("highway")):
            hw = w.tags.get("highway")
            ow = oneway(w.tags)
            refs = [nd.ref for nd in w.nodes]
            for i, r in enumerate(refs):
                if ow and r in cams and len(refs) > 1:
                    nb[r] = (refs[max(i - 1, 0)], refs[min(i + 1, len(refs) - 1)], ow)
                if r in hz_nodes and hz_nodes[r][2] == "bump" and hw not in SKIP_BUMP_HIGHWAY:
                    valid_bumps.add(r)
    hz = [v for nid, v in hz_nodes.items() if v[2] != "bump" or nid in valid_bumps]
    if nb:
        want = {x for a, b, _ in nb.values() for x in (a, b)}
        pos = {n.id: (n.location.lat, n.location.lon) for n in osmium.FileProcessor(pbf, osmium.osm.NODE).with_filter(IdFilter(want)) if n.location.valid()}
        for cid, (a, b, ow) in nb.items():
            if a in pos and b in pos:
                cams[cid][2] = (bearing(*pos[a], *pos[b]) + (180 if ow < 0 else 0)) % 360

    sections = [(*loc[f], *loc[t], ms, ref) for f, t, ms, ref in secs if f in loc and t in loc]
    return cams, hz, sections

def inside(b, la, lo):
    return b is None or (b[0] <= lo <= b[2] and b[1] <= la <= b[3])

def write(path, rid, osm_date, cams, hz, sections, bbox=None):
    for e in ("", "-wal", "-shm", "-journal"):
        if os.path.exists(path + e): os.remove(path + e)
    d = sqlite3.connect(path)
    d.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    d.executemany("INSERT INTO meta VALUES (?,?)", [("osm_date", osm_date), ("region_id", rid), ("schema_version", "1")])
    # rtree mantido para leitores fora do Android; o app consulta as tabelas (o SQLite do Android não tem rtree).
    d.execute("""CREATE TABLE cameras (id INTEGER PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL, direction_deg REAL, maxspeed_kmh INTEGER,
  kind TEXT NOT NULL, source TEXT NOT NULL, source_ref TEXT, verified INTEGER NOT NULL, updated_at TEXT NOT NULL)""")
    d.execute("CREATE VIRTUAL TABLE cameras_rtree USING rtree(id, min_lat, max_lat, min_lon, max_lon)")
    for nid, (la, lo, dr, ms, k) in cams.items():
        if not inside(bbox, la, lo): continue
        cur = d.execute("INSERT INTO cameras(lat,lon,direction_deg,maxspeed_kmh,kind,source,source_ref,verified,updated_at) VALUES (?,?,?,?,?,'osm',?,0,?)", (la, lo, dr, ms, k, f"n{nid}", NOW))
        d.execute("INSERT INTO cameras_rtree VALUES (?,?,?,?,?)", (cur.lastrowid, la, la, lo, lo))
    d.execute("CREATE TABLE hazards (id INTEGER PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL, kind TEXT NOT NULL, source_ref TEXT)")
    d.execute("CREATE VIRTUAL TABLE hazards_rtree USING rtree(id, min_lat, max_lat, min_lon, max_lon)")
    for la, lo, k, ref in hz:
        if not inside(bbox, la, lo): continue
        cur = d.execute("INSERT INTO hazards(lat,lon,kind,source_ref) VALUES (?,?,?,?)", (la, lo, k, ref))
        d.execute("INSERT INTO hazards_rtree VALUES (?,?,?,?,?)", (cur.lastrowid, la, la, lo, lo))
    d.execute("""CREATE TABLE sections (id INTEGER PRIMARY KEY, from_lat REAL NOT NULL, from_lon REAL NOT NULL,
  to_lat REAL NOT NULL, to_lon REAL NOT NULL, maxspeed_kmh INTEGER, source_ref TEXT)""")
    d.execute("CREATE VIRTUAL TABLE sections_rtree USING rtree(id, min_lat, max_lat, min_lon, max_lon)")  # ponto de início
    for fa, fo, ta, to, ms, ref in sections:
        if not (inside(bbox, fa, fo) and inside(bbox, ta, to)): continue
        cur = d.execute("INSERT INTO sections(from_lat,from_lon,to_lat,to_lon,maxspeed_kmh,source_ref) VALUES (?,?,?,?,?,?)", (fa, fo, ta, to, ms, ref))
        d.execute("INSERT INTO sections_rtree VALUES (?,?,?,?,?)", (cur.lastrowid, fa, fa, fo, fo))
    n = d.execute("SELECT (SELECT count(*) FROM cameras), (SELECT count(direction_deg) FROM cameras), (SELECT count(*) FROM hazards), (SELECT count(*) FROM sections)").fetchone()
    print(f"{rid}: radares {n[0]} (com sentido {n[1]}), lombadas/passagens {n[2]}, trechos {n[3]}")
    d.commit(); d.execute("VACUUM"); d.close()

if __name__ == "__main__":
    pbf, osm_date = sys.argv[1:3]
    data = extract(pbf)
    for arg in sys.argv[3:]:
        rid, rest = arg.split("=", 1)
        path, _, bb = rest.partition("@")
        write(path, rid, osm_date, *data, bbox=[float(x) for x in bb.split(",")] if bb else None)
