import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// La web habla directamente con Supabase (VITE_SUPABASE_URL): no hay API propia a la que hacer de proxy.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
  worker: { format: "es" },
  optimizeDeps: { exclude: ["web-ifc"] },
  build: { target: "es2022", chunkSizeWarningLimit: 4000 },
});
