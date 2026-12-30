import { useState } from "react";
import type { Esquemas } from "../api/tipos";

/**
 * Lo que identifica al negocio en el encabezado: su logo y la dirección del local. Mientras cargan los datos (o si
 * no se pueden leer) queda el rótulo genérico: nunca bloquea el panel.
 */
export function CabeceraNegocio({ datos }: { datos: Esquemas["SettingsOut"] | null }) {
  const logo = datos?.logo_url ?? null;
  const [logoFallido, setLogoFallido] = useState<string | null>(null);
  const direccion = datos?.settings.local_direccion;

  return (
    <div className="marco-negocio">
      {logo !== null && logo !== logoFallido && (
        <img className="marco-logo" src={logo} alt="Logo del negocio" onError={() => setLogoFallido(logo)} />
      )}
      <span className="marco-nombre">
        <strong>Panel del negocio</strong>
        {direccion && <small>{direccion}</small>}
      </span>
    </div>
  );
}
