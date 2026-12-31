import { useId, type ReactNode } from "react";
import { LIMITE_TURNOS, type Turno } from "../../api/turnos";
import { Boton } from "../ui/Boton";
import { EstadoCargando } from "../ui/Estados";
import { Hoja } from "../ui/Hoja";
import { TrasUnMomento } from "../TrasUnMomento";
import { AccionesTurno } from "./AccionesTurno";
import type { AlCambiar } from "./cambios";
import { cambioVencido, cuando, diaCorto, diaDe, horaDe } from "./fechas";
import { nombreCompleto, pedidoVencido } from "./personas";
import type { Pedidos } from "./usePedidos";
import "./turnos.css";

/** "mié 30 10:00" */
const corto = (iso: string) => `${diaCorto(diaDe(iso))} ${horaDe(iso)}`;

interface PropsDeFila {
  turno: Turno;
  ahora: number;
  alCambiar: AlCambiar;
  sinRespuesta?: (turno: Turno) => string;
  children: ReactNode;
}

function Fila({ turno, ahora, alCambiar, sinRespuesta, children }: PropsDeFila) {
  const id = useId();
  return (
    <li className="pedido" aria-labelledby={id}>
      <p id={id} className="pedido-nombre">
        {nombreCompleto(turno)}
      </p>
      {children}
      <AccionesTurno turno={turno} ahora={ahora} alCambiar={alCambiar} variante="fila" descritoPor={id} sinRespuesta={sinRespuesta} />
    </li>
  );
}

function Grupo({ titulo, children }: { titulo: string; children: ReactNode }) {
  const id = useId();
  return (
    <div role="group" aria-labelledby={id}>
      <h3 id={id} className="pedidos-grupo">
        {titulo}
      </h3>
      <ul className="pedidos-lista">{children}</ul>
    </div>
  );
}

interface Props {
  pedidos: Pedidos;
  ahora: number;
  alCambiar: AlCambiar;
  alCerrar: () => void;
  /** Lo que se hizo o falló: se muestra dentro de la hoja mientras está abierta. */
  aviso: ReactNode;
  /** Ver `Hoja`: mientras se espera al servidor no se cierra. */
  bloqueada?: boolean;
  /** Ver `AccionesTurno`. */
  sinRespuesta?: (turno: Turno) => string;
}

/** Hoja "Esperan tu OK": turnos nuevos y cambios de horario, cada grupo ordenado por vencimiento. */
export function EsperanTuOk({ pedidos, ahora, alCambiar, alCerrar, aviso, bloqueada, sinRespuesta }: Props) {
  const { nuevos, cambios, carga, error, reintentar } = pedidos;
  return (
    <Hoja titulo="Esperan tu OK" alCerrar={alCerrar} bloqueada={bloqueada}>
      {aviso}
      {carga === "cargando" && (
        <TrasUnMomento>
          <EstadoCargando />
        </TrasUnMomento>
      )}
      {error && (
        <>
          <p role="alert">{error}</p>
          <Boton variante="contorno" onClick={reintentar}>
            Reintentar
          </Boton>
        </>
      )}
      {carga === "lista" && !error && nuevos.length + cambios.length === 0 && <p>No hay nada esperando.</p>}
      {(nuevos.length >= LIMITE_TURNOS || cambios.length >= LIMITE_TURNOS) && (
        <p>Se muestran los primeros {LIMITE_TURNOS} de cada grupo.</p>
      )}
      {nuevos.length > 0 && (
        <Grupo titulo="Turnos nuevos">
          {nuevos.map((t) => (
            <Fila key={t.id} turno={t} ahora={ahora} alCambiar={alCambiar} sinRespuesta={sinRespuesta}>
              <p>
                {t.service_name} con {t.professional_name} · {diaCorto(diaDe(t.start_at))}, {horaDe(t.start_at)}
              </p>
              <p className="turno-meta">
                {pedidoVencido(t, ahora)
                  ? "Este pedido ya venció."
                  : t.pending_expires_at && `Vence ${cuando(t.pending_expires_at, ahora)}`}
              </p>
            </Fila>
          ))}
        </Grupo>
      )}
      {cambios.length > 0 && (
        <Grupo titulo="Cambios de horario">
          {cambios.map((t) => (
            <Fila key={t.id} turno={t} ahora={ahora} alCambiar={alCambiar} sinRespuesta={sinRespuesta}>
              <p>
                {corto(t.start_at)} <span aria-hidden="true">→</span>
                <span className="ui-solo-lectores">pide pasar a</span> {corto(t.starts_at_propuesto ?? "")}
              </p>
              <p className="turno-meta">
                {cambioVencido(t, ahora)
                  ? "El pedido venció. Sigue el horario original."
                  : `${t.service_name} con ${t.professional_name}${
                      t.cambio_pendiente_expira_at ? ` · vence ${cuando(t.cambio_pendiente_expira_at, ahora)}` : ""
                    }`}
              </p>
            </Fila>
          ))}
        </Grupo>
      )}
    </Hoja>
  );
}
