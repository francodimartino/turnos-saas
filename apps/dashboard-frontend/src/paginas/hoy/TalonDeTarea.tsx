import { useId, useRef } from "react";
import type { SinAtencion, TareaDeHoy } from "../../api/tiposDeHoy";
import { Boton } from "../../compartido/ui/Boton";
import { Sello } from "../../compartido/ui/Sello";
import { Talon } from "../../compartido/ui/Talon";
import { useTituloAjustado } from "../../compartido/ui/useTituloAjustado";
import type { TextosDeTarea } from "./textos";

interface Props {
  tarea: Exclude<TareaDeHoy, SinAtencion>;
  textos: TextosDeTarea;
  /** Aprobar y enviar piden `approve_bookings`: sin él el talón solo informa. */
  puedeActuar: boolean;
  sinConexion: boolean;
  alActuar: () => void;
}

export function TalonDeTarea({ tarea, textos, puedeActuar, sinConexion, alActuar }: Props) {
  const id = useId();
  const titulo = useRef<HTMLHeadingElement>(null);
  useTituloAjustado(titulo);
  const enviada = tarea.tipo !== "aprobar" && tarea.destinatarios.length > 0 && tarea.destinatarios.every((d) => d.enviado);
  return (
    <Talon
      variante="tarea"
      className={`hoy-tarea hoy-tarea-${tarea.tipo}`}
      aria-labelledby={id}
      pie={
        puedeActuar &&
        // "Enviado" no usa `disabled`: es adonde vuelve el foco al cerrar la hoja.
        (enviada ? (
          <Boton aria-disabled="true" aria-describedby={id}>
            Enviado
          </Boton>
        ) : (
          // Sin `disabled`: el aviso de sin conexión llega solo y no puede sacarle el foco a nadie.
          <Boton aria-describedby={id} aria-disabled={sinConexion || undefined} onClick={sinConexion ? undefined : alActuar}>
            {textos.boton}
          </Boton>
        ))
      }
    >
      <p className="hoy-cifra">{textos.cifra}</p>
      <h2 ref={titulo} id={id} className="hoy-tarea-titulo">
        {textos.titulo}
      </h2>
      <p className="hoy-tarea-detalle">{textos.detalle}</p>
      {enviada && <Sello texto="HECHO" />}
    </Talon>
  );
}
