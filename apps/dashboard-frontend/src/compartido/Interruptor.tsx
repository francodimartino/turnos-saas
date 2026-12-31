import { useId } from "react";
import "./interruptor.css";

interface Props {
  nombre: string;
  explicacion: string;
  /** Nombre accesible, cuando el visible solo no alcanza (por ejemplo, se suma la persona). */
  etiqueta?: string;
  activo: boolean;
  deshabilitado?: boolean;
  alCambiar?: (activo: boolean) => void;
}

/** Un interruptor: nombre y explicación a la izquierda; el estado, escrito (Sí o No), a la derecha. */
export function Interruptor({ nombre, explicacion, etiqueta, activo, deshabilitado = false, alCambiar }: Props) {
  const id = useId();
  return (
    <label className="ui-casilla interruptor">
      <span className="interruptor-textos">
        <strong>{nombre}</strong>
        <small id={id}>{explicacion}</small>
      </span>
      <input
        type="checkbox"
        role="switch"
        aria-label={etiqueta ?? nombre}
        aria-describedby={id}
        checked={activo}
        disabled={deshabilitado}
        readOnly={alCambiar === undefined}
        onChange={alCambiar === undefined ? undefined : (e) => alCambiar(e.target.checked)}
      />
      <span className="interruptor-estado" aria-hidden="true">
        {activo ? "Sí" : "No"}
      </span>
    </label>
  );
}
