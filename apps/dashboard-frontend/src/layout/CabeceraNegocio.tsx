import { useState, type ReactNode } from "react";
import type { Esquemas } from "../api/tipos";

/**
 * Lo que identifica al negocio en el encabezado: su logo y su nombre, o el selector si la cuenta tiene varios. Si la
 * lista de negocios no se pudo leer queda el rótulo genérico: nunca bloquea el panel.
 */
export function CabeceraNegocio({
  datos,
  nombre,
  selector,
}: {
  datos: Esquemas["SettingsOut"] | null;
  /** El del único negocio de la cuenta. */
  nombre?: string;
  /** Con varios negocios, reemplaza al nombre (`SelectorNegocio`). */
  selector?: ReactNode;
}) {
  const logo = datos?.logo_url ?? null;
  const [logoFallido, setLogoFallido] = useState<string | null>(null);

  return (
    <div className="marco-negocio">
      {logo !== null && logo !== logoFallido && (
        <img className="marco-logo" src={logo} alt="Logo del negocio" onError={() => setLogoFallido(logo)} />
      )}
      {selector ?? <strong className="marco-nombre">{nombre ?? "Panel del negocio"}</strong>}
    </div>
  );
}
