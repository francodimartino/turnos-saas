import type { ReactNode } from "react";
import { Boton } from "./Boton";

/** No hay nada que mostrar: se explica qué va a aparecer y, si se puede, se ofrece la acción. */
export function EstadoVacio({ titulo, children, accion }: { titulo: string; children?: ReactNode; accion?: ReactNode }) {
  return (
    <div className="ui-estado ui-estado-vacio">
      <p className="ui-estado-titulo">{titulo}</p>
      {children && <p>{children}</p>}
      {accion}
    </div>
  );
}

export function EstadoCargando({ mensaje = "Cargando…" }: { mensaje?: string }) {
  return (
    <div className="ui-estado ui-estado-cargando" role="status" aria-busy="true">
      <p>{mensaje}</p>
      <span className="ui-barra" aria-hidden="true" />
      <span className="ui-barra" aria-hidden="true" />
      <span className="ui-barra" aria-hidden="true" />
    </div>
  );
}

export function EstadoError({ mensaje, alReintentar }: { mensaje: string; alReintentar?: () => void }) {
  return (
    <div className="ui-estado ui-estado-error">
      <p role="alert">{mensaje}</p>
      {alReintentar && (
        <Boton variante="secundario" onClick={alReintentar}>
          Reintentar
        </Boton>
      )}
    </div>
  );
}
