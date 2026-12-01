#!/usr/bin/env python3
"""
Gera catalog.json e prepara os arquivos para upload em GitHub Releases (ou servidor local).
Se já existir um catalog.json anterior na Release do GitHub (ou em out/release/catalog.json),
preserva todas as regiões já publicadas anteriormente e atualiza/adiciona as recém-compiladas!

Uso:
  python build-catalog.py <release_tag> [base_url] [dist_dir]
"""
import json
import os
import shutil
import sys
import urllib.request

DIR = os.path.dirname(os.path.abspath(__file__))
REGIONS_FILE = os.path.join(DIR, "regions-br.json")
OUT_DIR = os.path.join(DIR, "out")
LATEST_CATALOG_URL = "https://github.com/francivaldo-alves/gps-moto-mapas/releases/latest/download/catalog.json"

release = sys.argv[1] if len(sys.argv) > 1 else "mapas-2026-11-29"
base_url = (
    sys.argv[2]
    if len(sys.argv) > 2
    else f"https://github.com/francivaldo-alves/gps-moto-mapas/releases/download/{release}/"
)
if not base_url.endswith("/"):
    base_url += "/"
dist_dir = sys.argv[3] if len(sys.argv) > 3 else os.path.join(OUT_DIR, "release")

os.makedirs(dist_dir, exist_ok=True)

with open(REGIONS_FILE, "r", encoding="utf-8") as f:
    spec = json.load(f)

spec_by_id = {r["id"]: r for r in spec.get("regions", [])}
order_index = {r["id"]: idx for idx, r in enumerate(spec.get("regions", []))}

# 1. Carrega regiões já publicadas na última Release (para somar novas regiões sem apagar as antigas)
existing_by_id = {}
prev_catalog_url = os.environ.get("PREV_CATALOG_URL", LATEST_CATALOG_URL)
try:
    req = urllib.request.Request(prev_catalog_url, headers={"User-Agent": "GPSMoto-CatalogBuilder/1.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        prev = json.loads(resp.read().decode("utf-8"))
        prev_base = prev.get("baseUrl", base_url)
        if not prev_base.endswith("/"):
            prev_base += "/"
        for r in prev.get("regions", []):
            rid = r.get("id")
            if not rid:
                continue
            meta = spec_by_id.get(rid, {})
            # Se a região antiga estava em outra tag de release, preserva a URL absoluta dos arquivos dela
            files_fixed = []
            for fi in r.get("files", []):
                furl = fi.get("url", "")
                if furl and not furl.startswith("http") and prev_base != base_url:
                    furl = prev_base + furl
                files_fixed.append({**fi, "url": furl})
            existing_by_id[rid] = {
                **r,
                "name": meta.get("name", r.get("name", rid.upper())),
                "state": r.get("state") or meta.get("state"),
                "macroRegion": r.get("macroRegion") or meta.get("macroRegion", "Brasil"),
                "cities": r.get("cities") if r.get("cities") else meta.get("cities", []),
                "files": files_fixed,
            }
    print(f"Catálogo anterior carregado ({len(existing_by_id)} região(ões) existente(s)).")
except Exception as e:
    print(f"Aviso: não foi possível ler catálogo anterior ({e}); iniciando apenas com regiões locais.")

# 2. Percorre todas as regiões compiladas localmente em out/<id>/manifest.json e atualiza/adiciona
for entry in sorted(os.listdir(OUT_DIR)):
    reg_dir = os.path.join(OUT_DIR, entry)
    manifest_path = os.path.join(reg_dir, "manifest.json")
    if entry == "release" or not os.path.isdir(reg_dir) or not os.path.isfile(manifest_path):
        continue

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    rid = manifest.get("regionId", entry)
    meta = spec_by_id.get(rid, {})

    if meta:
        manifest["name"] = meta["name"]
        manifest["state"] = meta.get("state")
        manifest["macroRegion"] = meta.get("macroRegion")
        manifest["bbox"] = meta["bbox"]
        manifest["cities"] = meta["cities"]
        with open(manifest_path, "w", encoding="utf-8") as wf:
            json.dump(manifest, wf, ensure_ascii=False, indent=2)

    bbox = meta.get("bbox")
    if not bbox:
        raw_bbox = manifest.get("bbox")
        if isinstance(raw_bbox, str):
            bbox = [float(x) for x in raw_bbox.split(",")]
        elif isinstance(raw_bbox, list):
            bbox = [float(x) for x in raw_bbox]
        else:
            bbox = [0.0, 0.0, 0.0, 0.0]

    files_out = []
    for file_info in manifest.get("files", []):
        fname = file_info["name"]
        src_file = os.path.join(reg_dir, fname)
        if not os.path.isfile(src_file):
            raise FileNotFoundError(f"Arquivo ausente para região {rid}: {src_file}")
        asset_name = f"{rid}.{fname}"
        dst_file = os.path.join(dist_dir, asset_name)
        if not os.path.isfile(dst_file) or os.path.getsize(dst_file) != file_info["size"]:
            shutil.copy2(src_file, dst_file)
        files_out.append(
            {
                "name": fname,
                "url": asset_name,
                "size": file_info["size"],
                "sha256": file_info["sha256"],
            }
        )

    existing_by_id[rid] = {
        "id": rid,
        "name": meta.get("name", manifest.get("name", rid.upper())),
        "state": meta.get("state"),
        "macroRegion": meta.get("macroRegion", "Brasil"),
        "osmDate": manifest.get("osmDate", "")[:10],
        # Igual ao catálogo do workflow: sem isso o app trataria o pacote só de rotas ("br") como região de mapa.
        "routingOnly": bool(manifest.get("routingOnly", meta.get("routingOnly", False))),
        "bbox": bbox,
        "cities": meta.get("cities", manifest.get("cities", [])),
        "files": files_out,
    }

catalog_regions = sorted(
    existing_by_id.values(),
    key=lambda r: (order_index.get(r["id"], 999), r["id"]),
)

catalog = {
    "schemaVersion": 1,
    "release": release,
    "baseUrl": base_url,
    "regions": catalog_regions,
}

catalog_path = os.path.join(dist_dir, "catalog.json")
with open(catalog_path, "w", encoding="utf-8") as f:
    json.dump(catalog, f, ensure_ascii=False, indent=2)

print(f"Catálogo final gerado com {len(catalog_regions)} região(ões): {catalog_path}")
for r in catalog_regions:
    total_mb = sum(x["size"] for x in r["files"]) / 1e6
    print(f"  - [{r['id']}] {r['name']} ({total_mb:.1f} MB)")
