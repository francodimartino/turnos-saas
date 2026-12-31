import { render } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { ProveedorReautenticacion } from "../auth/Reautenticacion";
import { ProveedorSesion, useSesion } from "../auth/SesionContext";

/** Monta una pantalla dentro del proveedor de sesión (que consulta `GET /auth/sesion` al backend simulado). */
export function montarPantalla(pantalla: ReactElement, ruta = "/") {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <ProveedorSesion>
        <ProveedorReautenticacion>{pantalla}</ProveedorReautenticacion>
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

function TrasLaSesion({ children }: { children: ReactNode }) {
  const { estado } = useSesion();
  return estado.estado === "cargando" ? null : <>{children}</>;
}

/**
 * Como en el panel, donde `RutaProtegida` no pinta la pantalla hasta saber quién es: para las pruebas que dependen de
 * la sesión o de un permiso. Con `montarPantalla` los datos pueden llegar antes que la sesión, y en ese rato no están
 * las acciones (o se lee "no tenés permiso"). La pantalla aparece después, así que se la busca con `findBy*`.
 */
export function montarConSesion(pantalla: ReactElement, ruta = "/") {
  return montarPantalla(<TrasLaSesion>{pantalla}</TrasLaSesion>, ruta);
}
