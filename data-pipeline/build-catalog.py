#!/usr/bin/env python3
"""
Gera catalog.json e prepara os arquivos para upload em GitHub Releases (ou servidor local).
Uso:
  python build-catalog.py <release_tag> [base_url] [dist_dir]

Exemplo:
  python build-catalog.py mapas-2026-11-30
  # Copia out/<id>/* para out/release/<id>.<file> e gera out/release/catalog.json
"""
import json
import os
import shutil
import sys

DIR = os.path.dirname(os.path.abspath(__file__))
REGIONS_FILE = os.path.join(DIR, "regions-br.json")
OUT_DIR = os.path.join(DIR, "out")

release = sys.argv[1] if len(sys.argv) > 1 else "mapas-2026-11-29"
base_url = (
    sys.argv[2]
    if len(sys.argv) > 2
    else f"https://github.com/francivaldo-alves/gps-moto-mapas/releases/download/{release}/"
)
dist_dir = sys.argv[3] if len(sys.argv) > 3 else os.path.join(OUT_DIR, "release")

os.makedirs(dist_dir, exist_ok=True)

with open(REGIONS_FILE, "r", encoding="utf-8") as f:
    spec = json.load(f)

spec_by_id = {r["id"]: r for r in spec.get("regions", [])}

catalog_regions = []

# Percorre todas as regiões compiladas em out/<id>/manifest.json
for entry in sorted(os.listdir(OUT_DIR)):
    reg_dir = os.path.join(OUT_DIR, entry)
    manifest_path = os.path.join(reg_dir, "manifest.json")
    if entry == "release" or not os.path.isdir(reg_dir) or not os.path.isfile(manifest_path):
        continue

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    rid = manifest.get("regionId", entry)
    meta = spec_by_id.get(rid, {})

    # Enriquecer manifest.json da região com nome/estado/cidades do regions-br.json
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

    catalog_regions.append(
        {
            "id": rid,
            "name": meta.get("name", manifest.get("name", rid.upper())),
            "state": meta.get("state"),
            "macroRegion": meta.get("macroRegion", "Brasil"),
            "osmDate": manifest.get("osmDate", "")[:10],
            "bbox": bbox,
            "cities": meta.get("cities", manifest.get("cities", [])),
            "files": files_out,
        }
    )

catalog = {
    "schemaVersion": 1,
    "release": release,
    "baseUrl": base_url if base_url.endswith("/") else f"{base_url}/",
    "regions": catalog_regions,
}

catalog_path = os.path.join(dist_dir, "catalog.json")
with open(catalog_path, "w", encoding="utf-8") as f:
    json.dump(catalog, f, ensure_ascii=False, indent=2)

print(f"Catálogo gerado com {len(catalog_regions)} região(ões): {catalog_path}")
for r in catalog_regions:
    total_mb = sum(x["size"] for x in r["files"]) / 1e6
    print(f"  - [{r['id']}] {r['name']} ({total_mb:.1f} MB)")
