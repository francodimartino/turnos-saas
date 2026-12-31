import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";
import { reiniciarRelojDelServidor } from "../api/relojDelServidor";
import { reiniciarIntentos } from "../paginas/negocio/reserva/intento";

// findBy*/waitFor esperan 1 s por defecto: bajo carga una espera correcta puede vencer sin que haya un bug.
configure({ asyncUtilTimeout: 10_000 });

afterEach(() => {
  cleanup();
  reiniciarRelojDelServidor();
  reiniciarIntentos();
});
