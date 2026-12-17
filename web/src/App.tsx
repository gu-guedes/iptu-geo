import maplibregl, { Map } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";

type Divergencia = {
  id: number;
  tipo: string;
  status: "pendente" | "confirmada" | "descartada";
  inscricao: string | null;
  inscricao_lote: string;
  endereco: string | null;
  area_cadastro_m2: number | null;
  area_medida_m2: number | null;
  centro: [number, number];
};

const ROTULO: Record<string, string> = {
  ampliacao_nao_declarada: "Ampliação não declarada",
  edificacao_nova: "Edificação nova",
  area_menor: "Área menor que a cadastrada",
  lote_sem_inscricao: "Lote sem inscrição",
  uso_divergente: "Uso divergente",
};

// Ortofoto COG colocada em ./data (montado em /data no TiTiler)
const ORTOFOTO = "/data/ortofoto.tif";
const USUARIO = "fiscal.dev"; // TODO: autenticação

const origem = window.location.origin;

export default function App() {
  const mapa = useRef<Map | null>(null);
  const [itens, setItens] = useState<Divergencia[]>([]);
  const [sel, setSel] = useState<Divergencia | null>(null);

  async function carregar() {
    const r = await fetch("/api/divergencias?status=pendente");
    setItens(r.ok ? await r.json() : []);
  }

  useEffect(() => {
    const m = new maplibregl.Map({
      container: "mapa",
      center: [-45.2318, -21.2427],
      zoom: 17,
      style: {
        version: 8,
        sources: {
          osm: {
            type: "raster",
            tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
            tileSize: 256,
            attribution: "© OpenStreetMap",
          },
          lotes: { type: "vector", tiles: [`${origem}/tiles/lotes/{z}/{x}/{y}`] },
          edificacoes: { type: "vector", tiles: [`${origem}/tiles/edificacoes/{z}/{x}/{y}`] },
          divergencias: { type: "vector", tiles: [`${origem}/tiles/divergencias/{z}/{x}/{y}`] },
        },
        layers: [
          { id: "osm", type: "raster", source: "osm" },
          {
            id: "lotes", type: "line", source: "lotes", "source-layer": "lotes",
            paint: { "line-color": "#ffffff", "line-width": 1 },
          },
          {
            id: "edificacoes", type: "line", source: "edificacoes", "source-layer": "edificacoes",
            paint: { "line-color": "#f97316", "line-width": 1.5, "line-dasharray": [2, 1] },
          },
          {
            id: "divergencias", type: "fill", source: "divergencias", "source-layer": "divergencias",
            filter: ["==", ["get", "status"], "pendente"],
            paint: { "fill-color": "#c2410c", "fill-opacity": 0.35 },
          },
        ],
      },
    });
    mapa.current = m;
    m.on("load", () => adicionarOrtofoto(m));
    carregar();
    return () => m.remove();
  }, []);

  // A ortofoto entra com os limites da imagem: sem isso o MapLibre pede tiles fora
  // da área do voo e o TiTiler responde 404 para cada um.
  async function adicionarOrtofoto(m: Map) {
    const url = encodeURIComponent(ORTOFOTO);
    const r = await fetch(`/raster/cog/bounds?url=${url}`);
    if (!r.ok) return;
    const { bounds } = (await r.json()) as { bounds: [number, number, number, number] };
    m.addSource("ortofoto", {
      type: "raster",
      tiles: [`${origem}/raster/cog/tiles/WebMercatorQuad/{z}/{x}/{y}?url=${url}`],
      tileSize: 256,
      bounds,
      minzoom: 14,
      maxzoom: 23,
    });
    m.addLayer({ id: "ortofoto", type: "raster", source: "ortofoto" }, "lotes");
    m.fitBounds(bounds, { padding: 20, duration: 0 });
  }

  function escolher(d: Divergencia) {
    setSel(d);
    mapa.current?.flyTo({ center: d.centro, zoom: 20 });
  }

  async function decidir(status: "confirmada" | "descartada") {
    if (!sel) return;
    await fetch(`/api/divergencias/${sel.id}/decisao`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status, usuario: USUARIO }),
    });
    setSel(null);
    await carregar();
    const src = mapa.current?.getSource("divergencias");
    if (src && "reload" in src) (src as unknown as { reload: () => void }).reload();
  }

  return (
    <div className="app">
      <aside className="lista">
        <h1>Divergências pendentes ({itens.length})</h1>
        {itens.map((d) => (
          <button key={d.id} className={`item ${sel?.id === d.id ? "ativo" : ""}`} onClick={() => escolher(d)}>
            <strong>{d.endereco ?? `Lote ${d.inscricao_lote}`}</strong>
            <small>{ROTULO[d.tipo] ?? d.tipo}</small>
            <small>
              Cadastro {d.area_cadastro_m2?.toFixed(0) ?? "0"} m² · Medido {d.area_medida_m2?.toFixed(0) ?? "0"} m²
            </small>
          </button>
        ))}
        {sel && (
          <div className="acoes">
            <button className="confirmar" onClick={() => decidir("confirmada")}>Confirmar</button>
            <button className="descartar" onClick={() => decidir("descartada")}>Descartar</button>
          </div>
        )}
      </aside>
      <div id="mapa" />
    </div>
  );
}
