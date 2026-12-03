#!/usr/bin/env bash
# Uso: build-region.sh <regionId> <pbfUrl> [minLon,minLat,maxLon,maxLat]
# Gera out/<regionId>/{render.pmtiles,routing.tar,manifest.json}. Idempotente: pula o que ja existe.
# ROUTING_ONLY=1: so routing.tar, dividido em partes < 2 GiB (limite por arquivo da Release do GitHub).
# Para refazer um artefato, apague-o em out/<regionId>/.
set -euo pipefail

ID=${1:?uso: $0 <regionId> <pbfUrl> [bbox minLon,minLat,maxLon,maxLat]}
URL=${2:?informe a URL do .osm.pbf}
BBOX=${3:-}
[[ $ID =~ ^[a-z0-9_-]+$ ]] || { echo "regionId invalido (use a-z 0-9 _ -)"; exit 1; }

DIR=$(cd "$(dirname "$0")" && pwd)
OUT=$DIR/out/$ID; CACHE=$DIR/cache; WORK=$DIR/work/$ID
mkdir -p "$OUT" "$CACHE" "$WORK"

VALHALLA=ghcr.io/valhalla/valhalla:latest
PLANETILER=ghcr.io/onthegomap/planetiler:latest
OSMIUM=stefda/osmium-tool:latest
JAVA_MEM=${JAVA_MEM:--Xmx3g}   # WSL com 5 GB; aumente para regioes grandes
ROUTING_ONLY=${ROUTING_ONLY:-0}

# 1. Download do PBF (cache; o mtime vem do Last-Modified; tenta openstreetmap.fr e fallback geofabrik.de)
PBF=$CACHE/$(basename "$URL")
if [[ -s $PBF ]]; then echo "[1/6] PBF ja baixado: $PBF"
else
  echo "[1/6] Baixando $URL"
  if ! curl -4 -fL -R --retry 4 --retry-all-errors --retry-delay 5 --connect-timeout 20 \
    -A "GPSMoto-MapBuilder/1.0 (+https://github.com/francivaldo-alves/gps-moto-mapas)" \
    -o "$PBF.part" "$URL"; then
    if [[ "$URL" == *"download.openstreetmap.fr"* ]]; then
      ALT_URL=$(echo "$URL" | sed -e 's|download.openstreetmap.fr/extracts|download.geofabrik.de|' \
        -e 's|southeast-latest|sudeste-latest|' -e 's|south-latest|sul-latest|' \
        -e 's|central-west-latest|centro-oeste-latest|' -e 's|northeast-latest|nordeste-latest|' \
        -e 's|north-latest|norte-latest|')
    else
      ALT_URL=$(echo "$URL" | sed -e 's|download.geofabrik.de|download.openstreetmap.fr/extracts|' \
        -e 's|sudeste-latest|southeast-latest|' -e 's|sul-latest|south-latest|' \
        -e 's|centro-oeste-latest|central-west-latest|' -e 's|nordeste-latest|northeast-latest|' \
        -e 's|norte-latest|north-latest|')
    fi
    echo "[1/6] Tentando mirror alternativo: $ALT_URL"
    curl -4 -fL -R --retry 5 --retry-all-errors --retry-delay 10 --connect-timeout 30 \
      -A "GPSMoto-MapBuilder/1.0" -o "$PBF.part" "$ALT_URL"
  fi
  mv "$PBF.part" "$PBF"
fi
OSM_DATE=$(date -u -r "$PBF" +%Y-%m-%dT%H:%M:%SZ)
BBOX_JSON=null; [[ -z $BBOX ]] || BBOX_JSON="\"$BBOX\""

# 2. Recorte opcional por bbox
IN=$PBF
if [[ -n $BBOX ]]; then
  IN=$WORK/in.osm.pbf
  if [[ -s $IN ]]; then echo "[2/6] Recorte ja feito"
  else echo "[2/6] Recortando bbox $BBOX"
    docker run --rm --entrypoint osmium -v "$CACHE:/c" -v "$WORK:/w" "$OSMIUM" \
      extract -b "$BBOX" --overwrite -o /w/in.osm.pbf "/c/$(basename "$PBF")"
  fi
else echo "[2/6] Sem bbox: usando PBF inteiro"; fi
INDIR=$(dirname "$IN"); INFILE=$(basename "$IN")

# 3. Render: Planetiler (OpenMapTiles). --download baixa lakes/natural earth/water polygons
if [[ $ROUTING_ONLY == 1 ]]; then echo "[3/6] ROUTING_ONLY: sem render"
elif [[ -s $OUT/render.pmtiles ]]; then echo "[3/6] render.pmtiles ja existe"
else echo "[3/6] Gerando render.pmtiles"
  mkdir -p "$WORK/pt" "$WORK/pt-data"
  docker run --rm -e JAVA_TOOL_OPTIONS="$JAVA_MEM" -v "$INDIR:/in" -v "$WORK/pt:/out" -v "$WORK/pt-data:/data" "$PLANETILER" \
    --osm-path="/in/$INFILE" --download --force --output=/out/render.pmtiles --tmpdir=/data/tmp
  sudo chmod -R a+rwX "$WORK/pt" 2>/dev/null || true
  mv "$WORK/pt/render.pmtiles" "$OUT/render.pmtiles"
fi

# 4. Roteamento: Valhalla -> tar unico com indice (tile_extract)
if [[ -s $OUT/routing.tar || -s $OUT/routing.tar.part00 ]]; then echo "[4/6] routing.tar ja existe"
else echo "[4/6] Gerando routing.tar"
  sudo rm -rf "$WORK/v" 2>/dev/null || rm -rf "$WORK/v"; mkdir -p "$WORK/v"
  docker run --rm --entrypoint bash -v "$INDIR:/in" -v "$WORK/v:/data" "$VALHALLA" -c "
    set -e
    valhalla_build_config --mjolnir-tile-dir /data/tiles --mjolnir-tile-extract /data/routing.tar > /data/config.json
    valhalla_build_tiles -c /data/config.json /in/$INFILE
    valhalla_build_extract -c /data/config.json -v
    chmod -R a+rwX /data"
  sudo chmod -R a+rwX "$WORK/v" 2>/dev/null || true
  mv "$WORK/v/routing.tar" "$OUT/routing.tar"
  cp "$WORK/v/config.json" "$WORK/config.json"
fi

if [[ $ROUTING_ONLY == 1 && -s $OUT/routing.tar ]]; then
  split -b 1900M -d -a 2 "$OUT/routing.tar" "$OUT/routing.tar.part"
  rm "$OUT/routing.tar"
fi

# 5. search.sqlite + cameras.sqlite (pyosmium em container python; idempotente)
if [[ $ROUTING_ONLY == 1 ]]; then
  # Pacote do país: sem busca, mas com os radares do Brasil inteiro (o app baixa só este arquivo, para valer sem região).
  if [[ -s $OUT/cameras.sqlite ]]; then echo "[5/6] ROUTING_ONLY: cameras ja existe"
  else echo "[5/6] ROUTING_ONLY: so cameras.sqlite (radares do pais)"
    docker run --rm -v "$DIR:/d" -v "$INDIR:/in:ro" -v "$OUT:/o" python:3.12-slim bash -c "
      (apt-get update -qq && apt-get install -y -qq libexpat1 >/dev/null; pip install -q --disable-pip-version-check --root-user-action=ignore osmium) && python /d/build_cameras.py /in/$INFILE $OSM_DATE $ID=/o/cameras.sqlite && chmod -R a+rwX /o"
  fi
elif [[ -s $OUT/search.sqlite && -s $OUT/cameras.sqlite ]]; then echo "[5/6] search/cameras ja existem"
else echo "[5/6] Gerando search.sqlite e cameras.sqlite"
  docker run --rm -v "$DIR:/d" -v "$INDIR:/in:ro" -v "$OUT:/o" python:3.12-slim bash -c "
    (apt-get update -qq && apt-get install -y -qq libexpat1 >/dev/null; pip install -q --disable-pip-version-check --root-user-action=ignore osmium) && python /d/build-search-cameras.py /in/$INFILE /o $ID $OSM_DATE && chmod -R a+rwX /o"
fi

# 6. Manifest
echo "[6/6] Gerando manifest.json"
file_json() { printf '{"name":"%s","size":%s,"sha256":"%s"}' "$1" "$(stat -c %s "$OUT/$1")" "$(sha256sum "$OUT/$1" | cut -d' ' -f1)"; }
cat > "$OUT/manifest.json.tmp" <<J
{
  "regionId": "$ID",
  "osmDate": "$OSM_DATE",
  "source": "$URL",
  "bbox": $BBOX_JSON,
  "generatedAt": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "routingOnly": $([[ $ROUTING_ONLY == 1 ]] && echo true || echo false),
  "files": [
    $(if [[ $ROUTING_ONLY == 1 ]]; then
        { for f in "$OUT"/routing.tar.part*; do file_json "$(basename "$f")"; echo; done; file_json cameras.sqlite; echo; } | paste -sd, -
      else
        printf '%s,%s,%s,%s' "$(file_json render.pmtiles)" "$(file_json routing.tar)" "$(file_json search.sqlite)" "$(file_json cameras.sqlite)"
      fi)
  ],
  "attribution": "OpenStreetMap contributors",
  "license": "ODbL"
}
J
mv "$OUT/manifest.json.tmp" "$OUT/manifest.json"
sudo rm -rf "$WORK/pt" "$WORK/pt-data" "$WORK/v" 2>/dev/null || rm -rf "$WORK/pt" "$WORK/pt-data" "$WORK/v" || true
ls -l "$OUT"
echo "Pronto: $OUT"
