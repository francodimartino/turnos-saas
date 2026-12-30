import { useRef, type ReactNode } from "react";
import { Outlet } from "react-router-dom";
import { useSesion } from "../auth/SesionContext";
import { leerSettings } from "../api/catalogo";
import type { Sesion } from "../api/auth";
import { temaDeMarca, variablesDeMarca } from "../compartido/ui/tema";
import { useCarga } from "../compartido/useCarga";
import { CabeceraNegocio } from "./CabeceraNegocio";
import { Navegacion } from "./Navegacion";
import { seccionesVisibles, type Seccion } from "./permisos";
import { SelectorNegocio } from "./SelectorNegocio";
import { SECCIONES } from "./secciones";
import "./marco.css";

interface Props {
  secciones?: readonly Seccion[];
}

/** Marco de las pantallas privadas: encabezado del negocio, navegación filtrada por permisos y cierre de sesión. */
export function Layout({ secciones = SECCIONES }: Props) {
  const { estado, negocios, salir } = useSesion();
  if (estado.estado !== "activa") return null;
  // Sin más de un negocio no hay nada que elegir y la interfaz no muestra ningún selector.
  const selector =
    negocios !== null && negocios.length > 1 ? (
      <SelectorNegocio negocios={negocios} actual={estado.sesion.tenantId} />
    ) : undefined;
  // La `key` rehace todo el panel al cambiar de negocio: ningún dato ni formulario del anterior sobrevive.
  return (
    <Marco
      key={estado.sesion.tenantId}
      sesion={estado.sesion}
      secciones={secciones}
      selector={selector}
      alSalir={() => void salir()}
    />
  );
}

interface PropsMarco {
  sesion: Sesion;
  secciones: readonly Seccion[];
  selector: ReactNode;
  alSalir: () => void;
}

function Marco({ sesion, secciones, selector, alSalir }: PropsMarco) {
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
        <CabeceraNegocio datos={datos} selector={selector} />
        <Navegacion secciones={seccionesVisibles(secciones, sesion)} alSalir={alSalir} />
      </div>
      <main className="marco-contenido" ref={contenido} tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
