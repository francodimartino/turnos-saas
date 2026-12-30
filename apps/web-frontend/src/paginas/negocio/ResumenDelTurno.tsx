import type { Negocio } from "../../api/negocios";
import { describirInstante, instanteDe } from "../../compartido/horarios/fechas";
import type { Horario } from "../../compartido/horarios/tipos";
import { formatearDuracion, formatearPrecio } from "./formatos";

type Servicio = Negocio["servicios"][number];

/** Servicio, profesional y día y hora de un turno elegido, en la zona horaria del negocio. */
export function ResumenDelTurno({ negocio, servicio, horario, zona }: { negocio: Negocio; servicio: Servicio; horario: Horario; zona: string }) {
  const instante = instanteDe(horario.inicio);
  const nombres = negocio.profesionales.filter((p) => horario.profesionales.includes(p.id)).map((p) => p.nombre);
  const precio = formatearPrecio(servicio.precio);
  return (
    <dl className="resumen-datos">
      <dt>Servicio</dt>
      <dd>
        {servicio.nombre} ({formatearDuracion(servicio.duracion_minutos)}
        {", "}
        <span className="no-cortar">{precio}</span>)
      </dd>
      <dt>{nombres.length > 1 ? "Disponibles" : "Profesional"}</dt>
      <dd>{nombres.join(", ")}</dd>
      {instante !== null && (
        <>
          <dt>Día y hora</dt>
          <dd>{describirInstante(instante, zona)}</dd>
        </>
      )}
    </dl>
  );
}
