import type { Negocio } from "../../../api/negocios";
import { fechaEnZona, fechaLarga, horaEnZona, instanteDe } from "../../../compartido/horarios/fechas";
import { formatearDuracion, formatearPrecio } from "../formatos";

export type Servicio = Negocio["servicios"][number];

/** Hora y fecha de un instante en el reloj del negocio; `null` si el texto no es una fecha. */
export function momentoDe(inicio: string, zona: string): { hora: string; fecha: string } | null {
  const instante = instanteDe(inicio);
  if (instante === null) return null;
  return { hora: horaEnZona(instante, zona), fecha: fechaLarga(fechaEnZona(instante, zona)) };
}

/** El pie del talón: servicio, con quién, cuánto dura y cuánto sale. */
export function DetalleDelTurno({ servicio, nombre, profesional }: { servicio: Servicio; nombre?: string; profesional: string }) {
  return (
    <p>
      <strong>{nombre ?? servicio.nombre}</strong> con {profesional} · {formatearDuracion(servicio.duracion_minutos)} ·{" "}
      <span className="no-cortar">{formatearPrecio(servicio.precio).replace(" ", "\u00a0")}</span>
    </p>
  );
}
