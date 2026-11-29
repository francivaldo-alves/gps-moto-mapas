# data-pipeline

Gera o pacote off-line de uma região: `render.pmtiles` (Planetiler, OpenMapTiles), `routing.tar` (Valhalla, tar único com índice) e `manifest.json` (tamanho + SHA-256, ODbL).

## Pré-requisitos
- WSL (Ubuntu-24.04) com Docker; ~5 GB de RAM (ajuste `JAVA_MEM`, padrão `-Xmx3g`).
- Imagens (baixadas sozinhas): `ghcr.io/onthegomap/planetiler`, `ghcr.io/valhalla/valhalla`, `stefda/osmium-tool` (só com bbox).

## Gerar novas regiões do Brasil em lote (regions-br.json + catalog.json)

O arquivo [regions-br.json](file:///d:/works/gps-moto/data-pipeline/regions-br.json) já traz **15 regiões do Brasil** prontas (Grande SP, Campinas/Circuito das Águas, Vale do Paraíba/Mantiqueira/Litoral Norte, Baixada Santista, Sorocaba, Interior Paulista, RJ, MG, ES, PR, SC, RS, DF/GO, BA).

Como você já tem o `sudeste-latest.osm.pbf` (864 MB) no `cache/`, gerar novas regiões do Sudeste (`sp-campinas`, `sp-vale-litoral`, `sp-litoral-sul`, `sp-sorocaba`, `rj`, `mg-sul-bh`, `es`) **não precisa baixar nada do Geofabrik** — ele recorta direto do cache local!

```powershell
# Listar todas as regiões pré-configuradas
wsl -d Ubuntu-24.04 -- bash -lc "cd /mnt/d/works/gps-moto/data-pipeline && sed -i 's/\r$//' *.sh && ./build-batch.sh --list"

# Compilar uma ou várias regiões de uma vez e atualizar o catalog.json
wsl -d Ubuntu-24.04 -- bash -lc "cd /mnt/d/works/gps-moto/data-pipeline && ./build-batch.sh sp-campinas sp-vale-litoral sp-litoral-sul rj"

# Ou apenas regerar o out/release/catalog.json com as regiões que já estão em out/
python data-pipeline\build-catalog.py mapas-2026-11-29
```

Depois, basta subir os arquivos gerados em `data-pipeline/out/release/` (`catalog.json` + `<id>.render.pmtiles`, `<id>.routing.tar`, `<id>.search.sqlite`, `<id>.cameras.sqlite`) na release do repositório GitHub `francivaldo-alves/gps-moto-mapas`, e todos aparecerão imediatamente na tela **Mapas off-line** do app para download!

## Gerar região avulsa (PowerShell)
```powershell
wsl -d Ubuntu-24.04 -- bash -lc "cd /mnt/d/works/gps-moto/data-pipeline && sed -i 's/\r$//' build-region.sh && ./build-region.sh monaco https://download.geofabrik.de/europe/monaco-latest.osm.pbf"
# com recorte (minLon,minLat,maxLon,maxLat):
wsl -d Ubuntu-24.04 -- bash -lc "cd /mnt/d/works/gps-moto/data-pipeline && ./build-region.sh vgp https://download.geofabrik.de/south-america/brazil/sudeste-latest.osm.pbf -47.15,-23.72,-46.85,-23.48"
```
Saída em `out/<regionId>/`. Idempotente: pula artefatos existentes (apague para refazer). PBFs ficam em `cache/`.

## Copiar para o celular
Abra o app uma vez antes (ele cria a pasta externa com o dono certo). Na abertura seguinte o app importa o pacote para a pasta interna e apaga a cópia externa.
```powershell
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
& $adb shell mkdir -p /sdcard/Android/data/com.gpsmoto.app/files/regions/vgp
# manifest.json por último: o app só importa quando todos os arquivos do manifest estão completos
Get-ChildItem out\vgp -Exclude manifest.json | ForEach-Object { & $adb push $_.FullName /sdcard/Android/data/com.gpsmoto.app/files/regions/vgp/ }
& $adb push out\vgp\manifest.json /sdcard/Android/data/com.gpsmoto.app/files/regions/vgp/
```

## Rota de teste (valhalla_service)
Config gerada fica em `work/<id>/config.json`; monte `out/<id>` em `/data`:
`valhalla_service /cfg.json route '{"locations":[{"lat":..,"lon":..},{"lat":..,"lon":..}],"costing":"motorcycle"}'`
