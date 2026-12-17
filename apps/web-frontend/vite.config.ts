import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";
import { validarUrlApi } from "./src/api/entorno";

export default defineConfig(({ mode }) => {
  // Falla al construir o arrancar el servidor si VITE_API_URL es inválida; si falta, solo en el build de Vercel (donde
  // la variable se carga en el panel) y, en cualquier caso, al abrir la página (src/main.tsx).
  const url = loadEnv(mode, import.meta.dirname, "VITE_").VITE_API_URL;
  if (mode !== "test" && (url !== undefined || process.env.VERCEL === "1")) validarUrlApi(url);

  return {
    plugins: [react()],
    server: { port: 5173 },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      include: ["src/**/*.test.{ts,tsx}"],
      restoreMocks: true,
      // Origen del backend de los tests: ningún test sale a la red, los pedidos los atiende un backend simulado.
      env: { VITE_API_URL: "https://reservas-api.test" },
      // Bajo carga (otra suite o varios procesos en paralelo) el límite por defecto de 5 s
      // vence en tests que son correctos pero lentos de renderizar: 30 s da margen (medido: la suite llega a tardar 6 veces más con otros procesos pesados) sin ocultar cuelgues.
      testTimeout: 30_000,
      hookTimeout: 30_000,
      // Procesos aislados y pocos: evita "Worker exited unexpectedly" y "heap out of memory"
      // cuando la máquina corre varios procesos pesados a la vez.
      pool: "forks",
      maxWorkers: 2,
    },
  };
});
