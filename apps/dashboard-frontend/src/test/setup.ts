import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";
import { reiniciarEstadoDeRefresh } from "../api/cliente";
import { olvidarNegocio } from "../api/negocioActivo";
import { olvidarInvitacion } from "../auth/invitacionPendiente";
import { CELULAR, fijarAncho } from "./estilos";

// Las pruebas parten de un celular: sin `matchMedia` la app se ve así, y el ancho se simula con `conAncho` (medios.ts).
// jsdom 31 trae el suyo, con 1024 px; se quita.
Object.defineProperty(window, "matchMedia", { value: undefined, writable: true, configurable: true });

// findBy*/waitFor esperan 1 s por defecto: bajo carga una espera correcta puede vencer sin que haya un bug.
// 10 s sigue fallando antes que el límite de 30 s del test entero, así que una regresión real se ve como error de aserción y no como timeout.
configure({ asyncUtilTimeout: 10_000 });

afterEach(() => {
  cleanup();
  reiniciarEstadoDeRefresh();
  olvidarNegocio();
  olvidarInvitacion();
  fijarAncho(CELULAR);
});
