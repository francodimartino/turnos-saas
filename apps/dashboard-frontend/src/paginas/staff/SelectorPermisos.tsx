import type { Permiso } from "../../api/generado/permisos";
import { Interruptor } from "../../compartido/Interruptor";
import { CATALOGO_PERMISOS } from "./catalogoPermisos";

interface Props {
  seleccion: readonly Permiso[];
  alCambiar?: (nueva: Permiso[]) => void;
}

/** Un interruptor por permiso del catálogo, con lo que deja hacer. Sin `alCambiar`, solo se miran. */
export function SelectorPermisos({ seleccion, alCambiar }: Props) {
  return (
    <div>
      {CATALOGO_PERMISOS.map((p) => (
        <Interruptor
          key={p.clave}
          nombre={p.etiqueta}
          explicacion={p.descripcion}
          activo={seleccion.includes(p.clave)}
          deshabilitado={alCambiar === undefined}
          alCambiar={
            alCambiar && ((marcado) => alCambiar(marcado ? [...seleccion, p.clave] : seleccion.filter((k) => k !== p.clave)))
          }
        />
      ))}
    </div>
  );
}
