import type { Map } from "maplibre-gl";
// Altura de cada edificação: altura_m (MDS do voo ou Open Buildings 2.5D) e, sem ela,
// 3 m por pavimento cadastrado.
const ALTURA = ["coalesce", ["get", "altura_m"], ["*", 3, ["get", "pavimentos"]]] as const;

/** Liga ou desliga a extrusão das edificações e inclina a câmera. */
export function alternarExtrusao(m: Map, ligar: boolean) {
  if (ligar && !m.getLayer("edificacoes-3d")) {
    m.addLayer({
      id: "edificacoes-3d",
      type: "fill-extrusion",
      source: "edificacoes",
      "source-layer": "edificacoes",
      paint: {
        "fill-extrusion-height": ALTURA as unknown as number,
        "fill-extrusion-base": 0,
        // Cor por altura: térreo claro, sobrado laranja, 3+ pavimentos vermelho
        "fill-extrusion-color": [
          "interpolate", ["linear"], ALTURA as unknown as number,
          3, "#fde68a", 6, "#f97316", 9, "#b91c1c",
        ],
        "fill-extrusion-opacity": 0.85,
      },
    });
  }
  if (!ligar && m.getLayer("edificacoes-3d")) m.removeLayer("edificacoes-3d");
  m.easeTo({ pitch: ligar ? 60 : 0, bearing: ligar ? -20 : 0, duration: 800 });
}

