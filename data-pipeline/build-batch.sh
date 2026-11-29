#!/usr/bin/env bash
# Compila uma ou mais regiões definidas em regions-br.json e gera out/release/catalog.json.
# Uso:
#   ./build-batch.sh sp-campinas sp-vale-litoral rj
#   ./build-batch.sh --list   (lista todas as regiões configuradas em regions-br.json)
#   ./build-batch.sh --all    (compila todas as regiões de regions-br.json)
set -euo pipefail

DIR=$(cd "$(dirname "$0")" && pwd)
REGIONS_JSON="$DIR/regions-br.json"

if [[ $# -eq 0 || "${1:-}" == "--list" ]]; then
  python3 - "$REGIONS_JSON" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    data = json.load(f)
print("Regiões disponíveis em regions-br.json:")
for r in data["regions"]:
    rid = r["id"]
    st = r.get("state", "")
    nm = r["name"]
    print(f"  {rid:20s} | {st:6s} | {nm}")
PY
  exit 0
fi

TARGETS=("$@")
if [[ "${1:-}" == "--all" ]]; then
  mapfile -t TARGETS < <(python3 - "$REGIONS_JSON" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    for r in json.load(f)["regions"]:
        print(r["id"])
PY
)
fi

for ID in "${TARGETS[@]}"; do
  INFO=$(python3 - "$REGIONS_JSON" "$ID" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    data = json.load(f)
sources = data["sources"]
reg = next((r for r in data["regions"] if r["id"] == sys.argv[2]), None)
if not reg:
    sys.exit(1)
url = sources[reg["source"]]
bbox = ",".join(str(x) for x in reg["bbox"])
print(f"{url}|{bbox}")
PY
) || { echo "Região '$ID' não encontrada em regions-br.json"; exit 1; }

  URL="${INFO%%|*}"
  BBOX="${INFO##*|}"
  echo "============================================================"
  echo "Compilando região: $ID ($BBOX)"
  echo "Fonte: $URL"
  echo "============================================================"
  "$DIR/build-region.sh" "$ID" "$URL" "$BBOX"
done

python3 "$DIR/build-catalog.py" "${RELEASE_TAG:-mapas-$(date -u +%Y-%m-%d)}"
