import { useState } from "react";
import type { Esquemas } from "../api/tipos";
import { Icono } from "./Icono";

/**
 * Encabezado con lo que identifica al negocio: su logo y la dirección del local. Mientras cargan los datos (o si
 * no se pueden leer) queda el encabezado genérico: nunca bloquea el panel.
 */
export function CabeceraNegocio({ datos }: { datos: Esquemas["SettingsOut"] | null }) {
  const logo = datos?.logo_url ?? null;
  const [logoFallido, setLogoFallido] = useState<string | null>(null);
  const direccion = datos?.settings.local_direccion;

  return (
    <header className="marco-cabecera">
      {logo !== null && logo !== logoFallido ? (
        <img className="marco-logo" src={logo} alt="Logo del negocio" onError={() => setLogoFallido(logo)} />
      ) : (
        <span className="marco-logo marco-logo-generico" aria-hidden="true">
          <Icono nombre="/local" />
        </span>
      )}
      <span className="marco-nombre">
        <strong>Panel del negocio</strong>
        {direccion && <small>{direccion}</small>}
      </span>
    </header>
  );
}
