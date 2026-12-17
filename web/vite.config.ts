import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": { target: "http://localhost:8000", rewrite: (p) => p.replace(/^\/api/, "") },
      "/tiles": { target: "http://localhost:3000", rewrite: (p) => p.replace(/^\/tiles/, "") },
      "/raster": { target: "http://localhost:8080", rewrite: (p) => p.replace(/^\/raster/, "") },
    },
  },
});
