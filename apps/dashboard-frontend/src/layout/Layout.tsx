import { useRef } from "react";
import { Outlet } from "react-router-dom";
import { useSesion } from "../auth/SesionContext";
import { leerSettings } from "../api/catalogo";
import type { Sesion } from "../api/auth";
import { temaDeMarca, variablesDeMarca } from "../compartido/ui/tema";
import { useCarga } from "../compartido/useCarga";
import { CabeceraNegocio } from "./CabeceraNegocio";
import { Navegacion } from "./Navegacion";
import { seccionesVisibles, type Seccion } from "./permisos";
import { SECCIONES } from "./secciones";
import "./marco.css";

interface Props {
  secciones?: readonly Seccion[];
}

/** Marco de las pantallas privadas: encabezado del negocio, navegación filtrada por permisos y cierre de sesión. */
export function Layout({ secciones = SECCIONES }: Props) {
  const { estado, salir } = useSesion();
  if (estado.estado !== "activa") return null;
  return <Marco sesion={estado.sesion} secciones={secciones} alSalir={() => void salir()} />;
}

function Marco({ sesion, secciones, alSalir }: { sesion: Sesion; secciones: readonly Seccion[]; alSalir: () => void }) {
  const { carga } = useCarga(leerSettings);
  const datos = carga.estado === "lista" ? carga.datos : null;
  const contenido = useRef<HTMLElement>(null);

  return (
    // El color del negocio tiñe el panel; sin color cargado quedan los neutros de `tokens.css`.
    <div className="marco" style={variablesDeMarca(temaDeMarca(datos?.settings.color_principal))}>
      {/* Botón y no enlace: la navegación por hash chocaría con el enrutador. */}
      <button type="button" className="marco-saltar" onClick={() => contenido.current?.focus()}>
        Saltar al contenido
      </button>
      <div className="marco-lateral">
        <CabeceraNegocio datos={datos} />
        <Navegacion secciones={seccionesVisibles(secciones, sesion)} alSalir={alSalir} />
      </div>
      <main className="marco-contenido" ref={contenido} tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
