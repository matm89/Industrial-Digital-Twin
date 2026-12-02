import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// En desarrollo, las llamadas /api van al backend (uvicorn en el puerto 8000).
export default defineConfig({
  plugins: [react()],
  base: "./", // rutas relativas: sirve igual desde FastAPI o dentro de un .exe
  server: { proxy: { "/api": "http://127.0.0.1:8000", "/openapi.json": "http://127.0.0.1:8000" } },
  build: { outDir: "dist", sourcemap: false },
});
