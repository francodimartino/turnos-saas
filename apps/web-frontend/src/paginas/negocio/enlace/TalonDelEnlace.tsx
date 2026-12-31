import { instanteDe, fechaEnZona, fechaLarga, horaEnZona } from "../../../compartido/horarios/fechas";
import { clases } from "../../../compartido/ui/clases";
import { Sello } from "../../../compartido/ui/Sello";
import { Talon } from "../../../compartido/ui/Talon";
import { formatearDuracion } from "../formatos";

interface Props {
  codigo: string;
  inicio: string;
  fin: string;
  zona: string;
  servicio?: string;
  profesional?: string;
  sello: "AGENDADO" | "CONFIRMADO" | "EN ESPERA" | "CANCELADO";
}

/** El talón del turno del enlace: código, hora, fecha y, debajo de la línea, con quién y cuánto dura. */
export function TalonDelEnlace({ codigo, inicio, fin, zona, servicio, profesional, sello }: Props) {
  const desde = instanteDe(inicio);
  const hasta = instanteDe(fin);
  const minutos = desde === null || hasta === null ? null : (hasta.getTime() - desde.getTime()) / 60_000;
  return (
    <Talon
      aria-label="Tu turno"
      className={clases("enlace-talon", sello === "EN ESPERA" && "enlace-talon-espera")}
      pie={
        servicio === undefined ? undefined : (
          <p>
            <strong>{servicio}</strong> con {profesional}
            {minutos !== null && ` · ${formatearDuracion(minutos)}`}
          </p>
        )
      }
    >
      <p className="enlace-talon-rotulo">Tu turno · {codigo}</p>
      {desde !== null && (
        <>
          <p className="enlace-talon-hora">{horaEnZona(desde, zona)}</p>
          <p className="enlace-talon-fecha">{fechaLarga(fechaEnZona(desde, zona))}</p>
        </>
      )}
      <Sello key={sello} texto={sello} variante="agendado" />
    </Talon>
  );
}
