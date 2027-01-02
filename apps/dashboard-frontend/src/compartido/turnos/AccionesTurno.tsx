import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  aprobarCambioTurno,
  aprobarTurno,
  cancelarTurno,
  completarTurno,
  moverTurno,
  rechazarCambioTurno,
  rechazarTurno,
  type ResultadoTurno,
  type Turno,
} from "../../api/turnos";
import { detalleTurno } from "../../api/agenda";
import { ErrorApi } from "../../api/cliente";
import { isoALocal, localAIso } from "../formato";
import { Boton } from "../ui/Boton";
import { Campo } from "../ui/Campo";
import { usePasoDeHoja } from "../ui/pasoDeHoja";
import type { AlCambiar } from "./cambios";
import { useEnVuelo } from "./enVuelo";
import { esIncierto, MENSAJE_HORARIO_PEDIDO_OCUPADO, textoError } from "./errores";
import { cambioVencido, diaCorto, diaDe, horaDe } from "./fechas";
import { nombreDePila, pedidoVencido, pideCambio } from "./personas";
import "./turnos.css";

/** Conflictos tras los cuales la pantalla ya no refleja la realidad: se vuelve a pedir y el mensaje queda arriba. */
const CODIGOS_DESACTUALIZADO = ["cambio_no_pendiente", "cambio_vencido", "turno_vencido", "estado_invalido", "turno_sin_quien_lo_atienda"];

export type Accion = "aprobar" | "rechazar" | "completar" | "mover" | "cancelar" | "aprobar_cambio" | "rechazar_cambio";

interface Props {
  turno: Turno;
  ahora: number;
  alCambiar: AlCambiar;
  /** `talon`: el pie del detalle, con todas las acciones. `fila`: una fila de pedidos, solo aprobar y rechazar. */
  variante: "talon" | "fila";
  /** Id del texto que dice de qué turno son los botones. */
  descritoPor?: string;
  /** Se llama al empezar a actuar (abrir una confirmación o mandar algo). */
  alActuar?: () => void;
  /** Se llama cuando una acción salió bien. */
  alHacer?: (accion: Accion) => void;
  /** Quien lo atendía ya no atiende: no se aprueba ni se mueve; se pasa (afuera) o se cancela. */
  sinAtencion?: boolean;
}

type Modo = "mover" | "cancelar" | "rechazar" | "completar" | "rechazar_cambio" | null;

const empezo = (turno: Turno, ahora: number) => Date.parse(turno.start_at) <= ahora;

/** El `modo` abierto solo tiene sentido mientras el turno siga en el estado que lo permite (una recarga puede cambiarlo). */
function modoVigente(modo: Modo, turno: Turno, ahora: number): Modo {
  if (modo === "rechazar_cambio") return pideCambio(turno) ? modo : null;
  if (modo === "rechazar") return turno.status === "pending" ? modo : null;
  if (modo === "completar") return turno.status === "confirmed" && empezo(turno, ahora) ? modo : null;
  if (modo === "mover") return turno.status === "confirmed" && !pideCambio(turno) ? modo : null;
  if (modo === "cancelar") return turno.status === "confirmed" ? modo : null;
  return modo;
}

/** Qué se dice cuando salió bien. "Le avisamos" solo si el servidor confirma que el aviso se está mandando. */
function textoHecho(accion: Accion, turno: Turno, r: ResultadoTurno): string {
  const nombre = nombreDePila(turno);
  const textos: Record<Accion, string> = {
    aprobar: "Aprobado.",
    rechazar: "Turno rechazado.",
    completar: "Marcado como completado.",
    mover: "Turno movido.",
    cancelar: "Cancelado. El horario quedó libre.",
    aprobar_cambio: "Cambiado.",
    rechazar_cambio: "Cambio rechazado.",
  };
  return r.aviso === "programado" && nombre ? `${textos[accion]} Le avisamos a ${nombre}.` : textos[accion];
}

interface PropsDeConfirmacion {
  pregunta: string;
  detalle?: string;
  si: string;
  trabajando: boolean;
  alConfirmar: () => void;
  volver: ReactNode;
  children?: ReactNode;
}

function Confirmacion({ pregunta, detalle, si, trabajando, alConfirmar, volver, children }: PropsDeConfirmacion) {
  return (
    <div className="turno-confirmar" role="group" aria-label={pregunta}>
      <p className="turno-pregunta" tabIndex={-1} data-foco>
        {pregunta}
      </p>
      {detalle && <p className="turno-detalle">{detalle}</p>}
      {children}
      <Boton disabled={trabajando} onClick={alConfirmar}>
        {trabajando ? "Confirmando…" : si}
      </Boton>
      {volver}
    </div>
  );
}

/** Acciones sobre un turno según su estado. Mover, cancelar, rechazar y completar se confirman antes. */
export function AccionesTurno({ turno, ahora, alCambiar, variante, descritoPor, alActuar, alHacer, sinAtencion = false }: Props) {
  const [modoElegido, setModo] = useState<Modo>(null);
  const [dia, setDia] = useState(() => diaDe(turno.start_at));
  const [hora, setHora] = useState(() => horaDe(turno.start_at));
  const [error, setError] = useState<string | null>(null);
  const [motivo, setMotivo] = useState("");
  // Qué acción se está mandando: su botón dice que está esperando.
  const [enCurso, setEnCurso] = useState<Accion | null>(null);
  const caja = useRef<HTMLDivElement>(null);
  const modoAnterior = useRef<Modo>(null);
  const montado = useRef(true);
  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
    };
  }, []);

  // El estado en vuelo se comparte por turno con las demás partes de la pantalla donde aparece el mismo turno.
  const { ocupados, tomar, soltar, sinLugar, marcarSinLugar, avisarSinSaber } = useEnVuelo();
  const trabajando = ocupados.has(turno.id);
  // La clave lleva el horario pedido: un pedido nuevo del mismo turno se puede volver a aprobar.
  const pedido = `${turno.id}|${turno.starts_at_propuesto}`;
  const pedidoSinLugar = pideCambio(turno) && sinLugar.has(pedido);
  // Si "Aprobar cambio" desaparece bajo el foco, pasa al botón que queda.
  const perdioAprobar = useRef(false);
  useEffect(() => {
    if (pedidoSinLugar && perdioAprobar.current) caja.current?.querySelector<HTMLElement>("button")?.focus();
    perdioAprobar.current = false;
  }, [pedidoSinLugar]);

  const vigente = modoVigente(modoElegido, turno, ahora);
  const modo = sinAtencion && vigente === "mover" ? null : vigente;
  // Si el turno cambió por una recarga, se descarta el modo que quedó abierto.
  if (modo !== modoElegido) setModo(modo);

  // Con una confirmación abierta, la hoja que la contiene se deja solo con su "Volver".
  usePasoDeHoja(modo !== null && turno.status !== "cancelled" && turno.status !== "completed", () => {
    setError(null);
    setModo(null);
  });

  // Al abrir o cerrar una confirmación los botones cambian: el foco pasa a lo nuevo para no perderse.
  useEffect(() => {
    const previo = modoAnterior.current;
    if (previo === modo) return;
    modoAnterior.current = modo;
    // Al volver, el foco queda en el botón que había abierto la confirmación.
    const destino =
      caja.current?.querySelector<HTMLElement>("[data-foco]") ??
      caja.current?.querySelector<HTMLElement>(`[data-abre="${previo}"]`) ??
      caja.current?.querySelector<HTMLElement>("button");
    destino?.focus();
  }, [modo]);

  /** Se vuelve a pedir todo; el foco queda en lo que contiene al turno, que sigue aunque sus botones cambien. */
  function verComoQuedo() {
    const contiene = caja.current?.closest<HTMLElement>(".ui-hoja, .agenda-panel, [data-foco-de-respaldo]");
    modoAnterior.current = null;
    setModo(null);
    contiene?.focus();
    alCambiar(undefined);
  }

  async function ejecutar(accion: Accion, pedir: () => Promise<ResultadoTurno>) {
    if (!tomar(turno.id)) return;
    alActuar?.();
    setEnCurso(accion);
    setError(null);
    try {
      const r = await pedir();
      setModo(null);
      alCambiar(r, { hecho: textoHecho(accion, turno, r), turnoId: turno.id });
      // Si el detalle ya se cerró, no hay nada que cerrar ni enfocar (podría haber otro abierto).
      if (montado.current) alHacer?.(accion);
    } catch (e) {
      const codigo = e instanceof ErrorApi ? e.codigo : "";
      if (accion === "aprobar_cambio" && codigo === "horario_ocupado") {
        perdioAprobar.current = true;
        marcarSinLugar(pedido);
        if (!montado.current) alCambiar(undefined, { error: MENSAJE_HORARIO_PEDIDO_OCUPADO, turnoId: turno.id });
      } else if (esIncierto(e)) {
        // Pudo haberse aplicado: no se afirma nada ni se ofrece repetir.
        avisarSinSaber({ alVer: () => detalleTurno(turno.id), alVisto: verComoQuedo });
      } else if (CODIGOS_DESACTUALIZADO.includes(codigo)) {
        // Ya se resolvió o venció: se refresca y el mensaje queda arriba, porque esto puede desaparecer.
        setModo(null);
        alCambiar(undefined, { error: textoError(e), turnoId: turno.id });
      } else if (!montado.current) {
        // Se cerró mientras esperaba: el error no se puede perder.
        alCambiar(undefined, { error: textoError(e), turnoId: turno.id });
      } else {
        setError(textoError(e));
      }
    } finally {
      setEnCurso(null);
      soltar(turno.id);
    }
  }

  if (turno.status === "cancelled" || turno.status === "completed") return null;

  const enTalon = variante === "talon";
  const principal = enTalon ? "cliente" : "primario";
  const describe = descritoPor ? { "aria-describedby": descritoPor } : {};
  const nombre = nombreDePila(turno);
  const cambio = pideCambio(turno);
  const elegir = (nuevo: Modo) => {
    if (nuevo) alActuar?.();
    setError(null);
    setModo(nuevo);
  };
  const volver = (
    <Boton variante="contorno" disabled={trabajando} onClick={() => elegir(null)}>
      Volver
    </Boton>
  );
  return (
    <div ref={caja} className={enTalon ? "turno-acciones" : "turno-acciones turno-acciones-fila"}>
      {modo === null && cambio && (
        <>
          {!sinAtencion && !cambioVencido(turno, ahora) && !pedidoSinLugar && (
            <Boton
              variante={principal}
              disabled={trabajando}
              {...describe}
              onClick={() => void ejecutar("aprobar_cambio", () => aprobarCambioTurno(turno.id))}
            >
              {enCurso === "aprobar_cambio" ? "Confirmando…" : "Aprobar cambio"}
            </Boton>
          )}
          <Boton variante="contorno" disabled={trabajando} {...describe} data-abre="rechazar_cambio" onClick={() => elegir("rechazar_cambio")}>
            {enTalon || cambioVencido(turno, ahora) || pedidoSinLugar ? "Rechazar cambio" : "Rechazar"}
          </Boton>
        </>
      )}
      {modo === null && turno.status === "pending" && (
        <>
          {!sinAtencion && !pedidoVencido(turno, ahora) && (
            <Boton
              variante={principal}
              disabled={trabajando}
              {...describe}
              onClick={() => void ejecutar("aprobar", () => aprobarTurno(turno.id))}
            >
              {enCurso === "aprobar" ? "Confirmando…" : "Aprobar"}
            </Boton>
          )}
          <Boton variante="contorno" disabled={trabajando} {...describe} data-abre="rechazar" onClick={() => elegir("rechazar")}>
            Rechazar
          </Boton>
        </>
      )}
      {modo === null && enTalon && turno.status === "confirmed" && (
        <>
          {empezo(turno, ahora) && (
            <Boton variante={cambio ? "contorno" : "cliente"} disabled={trabajando} data-abre="completar" onClick={() => elegir("completar")}>
              Marcar completado
            </Boton>
          )}
          {/* Con un cambio pedido, primero se responde el pedido y después se mueve. */}
          {!cambio && !sinAtencion && (
            <Boton
              variante="contorno"
              disabled={trabajando}
              data-abre="mover"
              onClick={() => {
                setDia(diaDe(turno.start_at));
                setHora(horaDe(turno.start_at));
                elegir("mover");
              }}
            >
              Mover
            </Boton>
          )}
          <Boton variante="enlace" disabled={trabajando} data-abre="cancelar" onClick={() => elegir("cancelar")}>
            Cancelar turno
          </Boton>
        </>
      )}
      {modo === "completar" && (
        <Confirmacion
          pregunta="¿Marcar como completado?"
          si="Sí"
          trabajando={trabajando}
          alConfirmar={() => void ejecutar("completar", () => completarTurno(turno.id))}
          volver={volver}
        />
      )}
      {modo === "cancelar" && (
        <Confirmacion
          pregunta={nombre ? `¿Cancelar el turno de ${nombre}?` : "¿Cancelar este turno?"}
          detalle={cambio ? "Se le avisa al cliente. También se cierra el pedido de cambio." : "Se le avisa al cliente."}
          si="Sí, cancelar"
          trabajando={trabajando}
          alConfirmar={() => void ejecutar("cancelar", () => cancelarTurno(turno.id))}
          volver={volver}
        />
      )}
      {modo === "rechazar" && (
        <Confirmacion
          pregunta={nombre ? `¿Rechazar el turno de ${nombre}?` : "¿Rechazar este turno?"}
          detalle="Se le avisa al cliente."
          si="Sí, rechazar"
          trabajando={trabajando}
          alConfirmar={() => void ejecutar("rechazar", () => rechazarTurno(turno.id, motivo))}
          volver={volver}
        >
          <label className="turno-motivo">
            Motivo (opcional)
            <textarea rows={2} maxLength={200} value={motivo} disabled={trabajando} onChange={(e) => setMotivo(e.target.value)} />
          </label>
          <p className="turno-detalle">El cliente lo puede ver en Mis turnos.</p>
        </Confirmacion>
      )}
      {modo === "rechazar_cambio" && (
        <Confirmacion
          pregunta={nombre ? `¿Rechazar el cambio de ${nombre}?` : "¿Rechazar este cambio?"}
          detalle={`Sigue el ${diaCorto(diaDe(turno.start_at))} a las ${horaDe(turno.start_at)}.`}
          si="Sí, rechazar"
          trabajando={trabajando}
          alConfirmar={() => void ejecutar("rechazar_cambio", () => rechazarCambioTurno(turno.id))}
          volver={volver}
        />
      )}
      {modo === "mover" && (
        <form
          className="turno-confirmar"
          aria-label="Mover turno"
          onSubmit={(ev) => {
            ev.preventDefault();
            if (dia && hora) void ejecutar("mover", () => moverTurno(turno.id, localAIso(`${dia}T${hora}`)));
          }}
        >
          <Campo etiqueta="Día" type="date" required value={dia} onChange={(e) => setDia(e.target.value)} data-foco />
          <Campo etiqueta="Hora" type="time" required value={hora} onChange={(e) => setHora(e.target.value)} />
          <p className="turno-detalle">{isoALocal(turno.start_at) === `${dia}T${hora}` ? "Elegí el horario nuevo." : "Se le avisa al cliente."}</p>
          <Boton type="submit" disabled={trabajando}>
            {enCurso === "mover" ? "Guardando…" : "Guardar cambio"}
          </Boton>
          {volver}
        </form>
      )}
      {(error || pedidoSinLugar) && <p role="alert">{error ?? MENSAJE_HORARIO_PEDIDO_OCUPADO}</p>}
    </div>
  );
}
