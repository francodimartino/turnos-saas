import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { detalleTurno } from "../../api/agenda";
import type { Turno } from "../../api/turnos";
import { rutaDePasar } from "../../compartido/bajas/BajaTerminada";
import { pedirSalida } from "../../compartido/salidas";
import { Boton } from "../../compartido/ui/Boton";
import { Pastilla } from "../../compartido/ui/Pastilla";
import { Sello } from "../../compartido/ui/Sello";
import { Talon } from "../../compartido/ui/Talon";
import { useTituloAjustado } from "../../compartido/ui/useTituloAjustado";
import { AccionesTurno, type Accion } from "../../compartido/turnos/AccionesTurno";
import type { AlCambiar } from "../../compartido/turnos/cambios";
import { cambioVencido, cuando, diaCorto, diaDe, diaYHora, horaDe } from "../../compartido/turnos/fechas";
import { nombreCompleto, pedidoVencido, pideCambio } from "../../compartido/turnos/personas";
import { AnularEnlace, type EstadoDeEnlace } from "./AnularEnlace";
import { NotasDeTurno } from "./NotasDeTurno";

interface Props {
  turno: Turno;
  ahora: number;
  /** El día que se está mirando: si el turno es de otro, el talón dice cuál. */
  diaVisible: string;
  puedeGestionar: boolean;
  alCambiar: AlCambiar;
  alHacer?: (accion: Accion) => void;
  recordatorioEnviado: boolean;
  alRecordar: () => void;
  alFallarNotas: (mensaje: string) => void;
  /** Hay un mensaje de WhatsApp preparándose: emite un enlace, así que al cerrarlo se vuelve a mirar. */
  mensajeAbierto: boolean;
  /** Turno por venir de quien ya no atiende. */
  sinAtencion?: boolean;
  /** Quien figura ya no atiende, sea cuando sea el turno: no se aprueba ni se mueve. */
  noAtiende?: boolean;
}

/** El talón de un turno: quién, qué, cuándo y lo que se puede hacer con él. */
export function DetalleTurno({ turno, ahora, diaVisible, puedeGestionar, alCambiar, alHacer, recordatorioEnviado, alRecordar, alFallarNotas, mensajeAbierto, sinAtencion = false, noAtiende = false }: Props) {
  const navegar = useNavigate();
  // Mientras no se elige qué nota queda, las acciones del turno no se ven (siguen montadas: no pierden lo suyo).
  const [notaEnChoque, setNotaEnChoque] = useState(false);
  const nombre = useRef<HTMLHeadingElement>(null);
  useTituloAjustado(nombre);
  const [enlace, setEnlace] = useState<EstadoDeEnlace>("no");
  const huboMensaje = useRef(false);
  useEffect(() => {
    if (mensajeAbierto) {
      huboMensaje.current = true;
      return;
    }
    if (!huboMensaje.current) return;
    huboMensaje.current = false;
    let vigente = true;
    detalleTurno(turno.id).then(
      (d) => vigente && setEnlace(d.enlace_en_uso ? "en_uso" : "no"),
      // Sin respuesta queda como estaba: al volver a abrir el turno se sabe.
      () => undefined,
    );
    return () => {
      vigente = false;
    };
  }, [mensajeAbierto, turno.id]);
  const cambio = pideCambio(turno);
  const dia = diaDe(turno.start_at);
  const conAcciones = puedeGestionar && (turno.status === "pending" || turno.status === "confirmed");

  // Se recuerda antes de la hora, a un turno confirmado, con quien lo atienda y alguien a quien escribirle. Con un
  // pedido de cambio sin resolver no: le pediría confirmar un horario que quiere cambiar.
  const seRecuerda =
    !sinAtencion && turno.status === "confirmed" && !cambio && Date.parse(turno.start_at) > ahora && !turno.sin_cliente_identificable;
  // La marca la borra la base cuando el turno cambia de horario.
  const viene = turno.status === "confirmed" && turno.cliente_confirmo;
  const pie = conAcciones && (
    <div className="turno-pie" hidden={notaEnChoque}>
      {seRecuerda && (
        // Ya enviado sigue pudiendo tomar el foco: al cerrar la hoja vuelve acá.
        <Boton
          variante={viene ? "contorno" : "cliente"}
          className="turno-recordatorio"
          aria-disabled={recordatorioEnviado || undefined}
          onClick={
            recordatorioEnviado
              ? undefined
              : alRecordar
          }
        >
          {recordatorioEnviado ? "Recordatorio enviado" : "Mandar recordatorio"}
        </Boton>
      )}
      {sinAtencion && (
        <Boton variante="cliente" onClick={() => pedirSalida(() => void navegar(rutaDePasar(turno.professional_id, turno.id)))}>
          Pasar a otra persona
        </Boton>
      )}
      {/* La clave evita que una confirmación abierta de un turno se aplique a otro. */}
      <AccionesTurno
        key={turno.id}
        turno={turno}
        ahora={ahora}
        variante="talon"
        alCambiar={alCambiar}
        sinAtencion={noAtiende}
        {...(alHacer ? { alHacer } : {})}
      />
    </div>
  );

  const talon = (
    <Talon variante="detalle" pie={pie} className="turno-talon">
      {turno.status === "completed" && <Sello texto="HECHO" />}
      {!cambio && (
        <p className="turno-rango">
          {dia !== diaVisible && `${diaCorto(dia)} · `}
          {horaDe(turno.start_at)} a {horaDe(turno.end_at)} · con {turno.professional_name}
        </p>
      )}
      <h2 ref={nombre} className="turno-nombre">{nombreCompleto(turno)}</h2>
      <p className="turno-servicio voz">
        {cambio ? `${turno.service_name} con ${turno.professional_name}` : turno.service_name}
      </p>
      {cambio && (
        <>
          <dl className="turno-cambio">
            <div>
              <dt>Ahora</dt>
              <dd>{diaYHora(turno.start_at)}</dd>
            </div>
            <div className="turno-cambio-pedido">
              <dt>Pide</dt>
              <dd>{diaYHora(turno.starts_at_propuesto ?? "")}</dd>
            </div>
          </dl>
          <p className="turno-meta">
            {cambioVencido(turno, ahora)
              ? "El pedido venció. Sigue el horario original."
              : turno.cambio_pendiente_expira_at && `El pedido vence ${cuando(turno.cambio_pendiente_expira_at, ahora)}.`}
          </p>
        </>
      )}
      {turno.status === "pending" && (
        <p className="turno-aviso">
          {pedidoVencido(turno, ahora)
            ? "Este pedido ya venció."
            : `Por aprobar${turno.pending_expires_at ? ` · vence ${cuando(turno.pending_expires_at, ahora)}` : ""}`}
        </p>
      )}
      {!cambio && turno.status !== "pending" && (
        <p className="turno-meta">
          {turno.status === "confirmed" ? "Agendado" : turno.status === "completed" ? "Completado" : "Cancelado"}
        </p>
      )}
      {viene && (
        <div className="turno-viene">
          <Pastilla tono="exito">✓ Viene</Pastilla>
          <p className="turno-meta">Confirmó desde su enlace.</p>
        </div>
      )}
      {sinAtencion && <p className="turno-sin-atencion">{turno.professional_name} ya no atiende.</p>}
      {!turno.sin_cliente_identificable && (
        <NotasDeTurno
          key={turno.id}
          turnoId={turno.id}
          clienteId={turno.end_customer_id}
          nombre={nombreCompleto(turno)}
          alFallarAfuera={alFallarNotas}
          alChocar={setNotaEnChoque}
          alSaberDelEnlace={(enUso) => setEnlace(enUso ? "en_uso" : "no")}
        />
      )}
    </Talon>
  );
  // Debajo del talón, fuera de sus acciones.
  return (
    <>
      {talon}
      {conAcciones && Date.parse(turno.start_at) > ahora && (
        <AnularEnlace key={turno.id} turnoId={turno.id} nombre={nombreCompleto(turno)} estado={enlace} alCambiar={setEnlace} />
      )}
    </>
  );
}
