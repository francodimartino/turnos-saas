import { instanteDe, fechaEnZona, fechaLarga, horaEnZona } from "../../../compartido/horarios/fechas";
import { clases } from "../../../compartido/ui/clases";
import { Sello } from "../../../compartido/ui/Sello";
import { Talon } from "../../../compartido/ui/Talon";
import { formatearDuracion } from "../formatos";

interface Props {
  /** Sin código el talón todavía no es de nadie: el rótulo dice qué es. */
  codigo?: string;
  rotulo?: string;
  etiqueta?: string;
  inicio: string;
  fin: string;
  zona: string;
  servicio?: string;
  profesional?: string;
  sello?: "AGENDADO" | "CONFIRMADO" | "EN ESPERA" | "CANCELADO";
}

/** El talón de un enlace privado: rótulo (con el código del turno), hora, fecha y, debajo de la línea, con quién y cuánto dura. */
export function TalonDelEnlace({ codigo, inicio, fin, zona, servicio, profesional, sello, rotulo = "Tu turno", etiqueta = "Tu turno" }: Props) {
  const desde = instanteDe(inicio);
  const hasta = instanteDe(fin);
  const minutos = desde === null || hasta === null ? null : (hasta.getTime() - desde.getTime()) / 60_000;
  return (
    <Talon
      aria-label={etiqueta}
      variante="tarea"
      className={clases("enlace-talon", sello !== undefined && "enlace-talon-sellado", sello === "EN ESPERA" && "enlace-talon-espera", (sello === "CONFIRMADO" || sello === "CANCELADO") && "enlace-talon-sello-largo")}
      pie={
        servicio === undefined ? undefined : (
          <p>
            <strong>{servicio}</strong> con {profesional}
            {minutos !== null && ` · ${formatearDuracion(minutos)}`}
          </p>
        )
      }
    >
      <p className="enlace-talon-rotulo">{codigo === undefined ? rotulo : `${rotulo} · ${codigo}`}</p>
      {desde !== null && (
        <>
          <p className="enlace-talon-hora">{horaEnZona(desde, zona)}</p>
          <p className="enlace-talon-fecha">{fechaLarga(fechaEnZona(desde, zona))}</p>
        </>
      )}
      {sello !== undefined && <Sello key={sello} texto={sello} variante="agendado" />}
    </Talon>
  );
}
