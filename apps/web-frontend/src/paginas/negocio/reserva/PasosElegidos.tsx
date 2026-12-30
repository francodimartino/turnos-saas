import type { Negocio } from "../../../api/negocios";
import { describirInstante, instanteDe } from "../../../compartido/horarios/fechas";
import type { Horario } from "../../../compartido/horarios/tipos";
import { formatearDuracion, formatearPrecio } from "../formatos";
import { PasoDeReserva } from "../PasoDeReserva";

type Servicio = Negocio["servicios"][number];

/** Lo elegido antes de los datos, como pasos hechos: para cambiar el horario está el botón del paso abierto. */
export function PasosElegidos({ negocio, servicio, horario, zona }: { negocio: Negocio; servicio: Servicio; horario: Horario; zona: string }) {
  const instante = instanteDe(horario.inicio);
  const profesionales = negocio.profesionales.filter((p) => horario.profesionales.includes(p.id)).map((p) => p.nombre);
  return (
    <>
      <PasoDeReserva
        numero={1}
        estado="hecho"
        titulo="Servicio"
        valor={
          <>
            {servicio.nombre} · {formatearDuracion(servicio.duracion_minutos)} · <span className="no-cortar">{formatearPrecio(servicio.precio)}</span>
          </>
        }
      />
      <PasoDeReserva numero={2} estado="hecho" titulo={profesionales.length > 1 ? "Disponibles" : "Profesional"} valor={profesionales.join(", ")} />
      {instante !== null && <PasoDeReserva numero={3} estado="hecho" titulo="Día y hora" valor={describirInstante(instante, zona)} />}
    </>
  );
}
