import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // Los navegadores que soporta el build publicado, fijos: el valor por defecto de Vite sube con cada versión mayor.
  build: { target: ["chrome107", "edge107", "firefox104", "safari16"] },
  server: { port: 5173 },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    // Bajo carga (otra suite o varios procesos en paralelo) el límite por defecto de 5 s
    // vence en tests que son correctos pero lentos de renderizar: 30 s da margen (medido: la suite llega a tardar 6 veces más con otros procesos pesados) sin ocultar cuelgues.
    testTimeout: 30_000,
    hookTimeout: 30_000,
    // Procesos aislados y pocos: evita "Worker exited unexpectedly" y "heap out of memory"
    // cuando la máquina corre varios procesos pesados a la vez.
    pool: "forks",
    maxWorkers: 2,
  },
});
