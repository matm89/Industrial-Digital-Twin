import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import pkg from "./package.json";

// En desarrollo, las llamadas /api van al backend (uvicorn en el puerto 8000).
export default defineConfig({
  plugins: [react()],
  define: { __APP_VERSION__: JSON.stringify(pkg.version) }, // versión del FE en el build
  base: "./", // rutas relativas: sirve igual desde FastAPI o dentro de un .exe
  server: { proxy: { "/api": "http://127.0.0.1:8000", "/openapi.json": "http://127.0.0.1:8000" } },
  build: { outDir: "dist", sourcemap: false },
});
