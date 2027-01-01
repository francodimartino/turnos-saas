import { useId, useRef } from "react";
import { useNavigate } from "react-router-dom";
import type { SinAtencion } from "../../api/tiposDeHoy";
import { rutaDePasar } from "../../compartido/bajas/BajaTerminada";
import { Boton } from "../../compartido/ui/Boton";
import { Talon } from "../../compartido/ui/Talon";
import { useTituloAjustado } from "../../compartido/ui/useTituloAjustado";
import { textosSinAtencion } from "./textos";

/** Turnos de quien ya no atiende: con una persona lleva a sus turnos; con varias, a Profesionales. */
export function TalonSinAtencion({ tarea }: { tarea: SinAtencion }) {
  const id = useId();
  const titulo = useRef<HTMLHeadingElement>(null);
  useTituloAjustado(titulo);
  const navegar = useNavigate();
  const { cifra, titulo: texto, detalle } = textosSinAtencion(tarea);
  const [unica] = tarea.profesionales;
  const destino = tarea.profesionales.length === 1 && unica ? rutaDePasar(unica.id) : "/profesionales";
  return (
    <Talon
      variante="tarea"
      className="hoy-tarea hoy-tarea-sin-atencion"
      aria-labelledby={id}
      pie={
        <Boton aria-describedby={id} onClick={() => void navegar(destino)}>
          Resolver
        </Boton>
      }
    >
      <p className="hoy-cifra">{cifra}</p>
      <h2 ref={titulo} id={id} className="hoy-tarea-titulo">
        {texto}
      </h2>
      <p className="hoy-tarea-detalle">{detalle}</p>
    </Talon>
  );
}
