import { MapboxOverlay } from "@deck.gl/mapbox";
import { Tile3DLayer } from "@deck.gl/geo-layers";
import { Tiles3DLoader } from "@loaders.gl/3d-tiles";
import type { Map } from "maplibre-gl";

let overlay: MapboxOverlay | null = null;

/**
 * Malha 3D texturizada do voo (OGC 3D Tiles gerado pelo OpenDroneMap), desenhada pelo
 * deck.gl dentro do próprio MapLibre, junto com lotes e divergências.
 * Devolve false se o tileset não existe (voo ainda não processado).
 */
export async function alternarMalha(m: Map, url: string, ligar: boolean): Promise<boolean> {
  if (!ligar) {
    if (overlay) m.removeControl(overlay as never);
    overlay = null;
    return true;
  }
  const r = await fetch(url, { method: "HEAD" }).catch(() => null);
  if (!r?.ok) return false;
  overlay = new MapboxOverlay({
    interleaved: true,
    layers: [
      new Tile3DLayer({
        id: "malha-voo",
        data: url,
        loader: Tiles3DLoader,
        // Ponto de vista do tileset: centraliza na primeira carga
        onTilesetLoad: (ts) => {
          const [lng, lat] = ts.cartographicCenter ?? [];
          if (lng !== undefined) m.flyTo({ center: [lng, lat], zoom: Math.max(m.getZoom(), 17), pitch: 60, maxDuration: 4000 });
        },
      }),
    ],
  });
  m.addControl(overlay as never);
  return true;
}
