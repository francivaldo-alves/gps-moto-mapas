// Gera assets/tolls-br.json: praças de pedágio do Brasil (OSM barrier=toll_booth) com tarifa de moto.
// Uso: node data-pipeline/build-tolls.mjs [saida.json]   (padrão: assets/tolls-br.json, embutido no app)
// O workflow mensal publica a tabela na Release; o app baixa a nova sem precisar de build.
// Formato compacto por praça: [lat, lon, motoBRL | null, direction= em graus (para onde a cabine está voltada) | null]
import { writeFileSync } from 'node:fs';

const QUERY = '[out:json][timeout:100];area["ISO3166-1"="BR"]->.a;(node["barrier"="toll_booth"](area.a););out;';
const SERVERS = ['https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter'];

let elements;
for (const url of SERVERS) {
  try {
    // Overpass às vezes não responde nunca: limite por servidor para o job mensal não travar.
    const r = await fetch(url, {
      method: 'POST',
      body: new URLSearchParams({ data: QUERY }),
      headers: { 'User-Agent': 'GPSMoto-TollBuilder/1.0' },
      signal: AbortSignal.timeout(150_000),
    });
    if (r.ok) ({ elements } = await r.json());
    if (elements) break;
  } catch {}
}
if (!elements) throw new Error('Overpass indisponível');

// "4.30BRL/motorcar;2.15BRL/motorcycle;…" ou com "Mo-Fr …;Sa-Su …": pega o primeiro valor de moto (dias úteis).
const moto = (charge = '') => {
  const m = charge.match(/([\d.]+)\s*BRL\/motorcycle/);
  return m ? Number(m[1]) : null;
};
const dirs = (d) => (d && /^[\d;]+$/.test(d) ? d.split(';').map(Number) : null);

const tolls = elements.map((e) => [+e.lat.toFixed(5), +e.lon.toFixed(5), moto(e.tags.charge), dirs(e.tags.direction)]);
writeFileSync(process.argv[2] ?? new URL('../assets/tolls-br.json', import.meta.url), JSON.stringify(tolls));
console.log(`${tolls.length} praças, ${tolls.filter((t) => t[2] != null).length} com tarifa de moto`);
