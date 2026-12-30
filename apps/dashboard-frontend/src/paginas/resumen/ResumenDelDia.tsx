import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import {
  ESTADOS_TURNO,
  LIMITE_TURNOS,
  listarCambiosPendientes,
  listarTurnos,
  type EstadoTurno,
  type Turno,
} from "../../api/turnos";
import { localAIso } from "../../compartido/formato";
import { EstadoCargando, EstadoError, EstadoVacio } from "../../compartido/ui/Estados";
import { Pastilla } from "../../compartido/ui/Pastilla";
import { Tarjeta } from "../../compartido/ui/Tarjeta";
import { useCarga } from "../../compartido/useCarga";
import { AccionesTurno } from "../../compartido/turnos/AccionesTurno";
import type { AlCambiar } from "../../compartido/turnos/cambios";
import { ProveedorEnVuelo } from "../../compartido/turnos/enVuelo";
import { avisoDeResultado } from "../../compartido/turnos/errores";
import { cambioVencido, etiquetaDia, horaDe, hoy, rango, sumarDias } from "../../compartido/turnos/fechas";
import { cuando, vencimiento, type Vencimiento } from "./presentacion";

/** Cuántos se listan en cada bloque; el resto se ve en Turnos. */
export const MAXIMO_EN_RESUMEN = 5;

const CONTEO: Record<EstadoTurno, string> = {
  confirmed: "Confirmados",
  pending: "Por aprobar",
  completed: "Completados",
  cancelled: "Cancelados",
};

interface Pendiente {
  tipo: "reserva" | "cambio";
  turno: Turno;
  vence: string | null;
}

interface Datos {
  deHoy: Turno[];
  porResolver: Pendiente[];
  /** Hora en que se pidieron los datos: con ella se separa lo que ya pasó de lo que falta. */
  ahora: number;
}

async function cargarResumen(dia: string, puedeAprobar: boolean): Promise<Datos> {
  const [deHoy, reservas, cambios] = await Promise.all([
    listarTurnos(rango(dia, "dia")),
    // Mismo rango que la lista de pendientes de la pantalla Turnos.
    listarTurnos({
      desde: localAIso(`${sumarDias(dia, -1)}T00:00`),
      hasta: localAIso(`${sumarDias(dia, 180)}T00:00`),
      estados: ["pending"],
    }),
    puedeAprobar ? listarCambiosPendientes() : Promise.resolve([]),
  ]);
  const porResolver: Pendiente[] = [
    ...reservas.map((turno) => ({ tipo: "reserva" as const, turno, vence: turno.pending_expires_at })),
    ...cambios.map((turno) => ({ tipo: "cambio" as const, turno, vence: turno.cambio_pendiente_expira_at })),
  ].sort((a, b) => Date.parse(a.vence ?? a.turno.start_at) - Date.parse(b.vence ?? b.turno.start_at));
  return { deHoy, porResolver, ahora: Date.now() };
}

const cliente = (t: Turno) =>
  t.sin_cliente_identificable ? "sin cliente identificable" : (t.customer_name ?? "Sin nombre");

interface PropsDeTarjetaPendiente {
  pendiente: Pendiente;
  dia: string;
  ahora: number;
  puedeAprobar: boolean;
  alCambiar: AlCambiar;
}

function TarjetaPendiente({ pendiente, dia, ahora, puedeAprobar, alCambiar }: PropsDeTarjetaPendiente) {
  const { tipo, turno, vence } = pendiente;
  const cambio = tipo === "cambio";
  const vencido = cambio && cambioVencido(turno, ahora);
  const plazo: Vencimiento | null = vencido ? { texto: "Vencido", urgente: true } : vencimiento(vence, ahora);
  return (
    <li className="inicio-pendiente" data-urgente={plazo?.urgente ?? false} data-vencido={vencido}>
      <p className="inicio-tipo">{cambio ? "Cambio de horario" : "Reserva para aprobar"}</p>
      {plazo && <Pastilla tono={plazo.urgente ? "urgente" : "neutro"}>{plazo.texto}</Pastilla>}
      <p className="inicio-datos">
        <strong>{cliente(turno)}</strong>
        <span>
          {cambio && turno.starts_at_propuesto !== null
            ? `${vencido ? "Pedía" : "Pide"} pasar de ${cuando(turno.start_at, dia)} a ${cuando(turno.starts_at_propuesto, dia)}`
            : `${turno.service_name} · ${cuando(turno.start_at, dia)} con ${turno.professional_name}`}
        </span>
      </p>
      {puedeAprobar && <AccionesTurno turno={turno} alCambiar={alCambiar} soloResolver />}
    </li>
  );
}

function ParaResolver({ datos, ...resto }: { datos: Datos; dia: string; puedeAprobar: boolean; alCambiar: AlCambiar }) {
  const { porResolver, ahora } = datos;
  return (
    <Tarjeta titulo="Para resolver" className="inicio-bloque inicio-resolver">
      {porResolver.length === 0 ? (
        <EstadoVacio titulo="No tenés nada pendiente.">
          Las reservas nuevas que necesiten aprobación van a aparecer acá.
        </EstadoVacio>
      ) : (
        <>
          <Pastilla tono="urgente" className="inicio-contador">
            {porResolver.length}
          </Pastilla>
          <ul className="inicio-pendientes">
            {porResolver.slice(0, MAXIMO_EN_RESUMEN).map((p) => (
              <TarjetaPendiente key={`${p.tipo}-${p.turno.id}`} pendiente={p} ahora={ahora} {...resto} />
            ))}
          </ul>
          <p className="inicio-pie">
            {porResolver.length > MAXIMO_EN_RESUMEN && <span>Se muestran {MAXIMO_EN_RESUMEN}. </span>}
            <Link to="/turnos">Ver pendientes en Turnos</Link>
          </p>
        </>
      )}
    </Tarjeta>
  );
}

function Proximos({ datos }: { datos: Datos }) {
  const { deHoy, ahora } = datos;
  // Lo que todavía no terminó: incluye el turno que está en curso.
  const proximos = deHoy
    .filter((t) => (t.status === "confirmed" || t.status === "pending") && Date.parse(t.end_at) > ahora)
    .sort((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at));
  return (
    <Tarjeta titulo="Próximos turnos" className="inicio-bloque inicio-proximos">
      <Link className="inicio-ver" to="/turnos">
        Ver agenda
      </Link>
      {proximos.length === 0 ? (
        <p>{deHoy.length === 0 ? "No hay turnos para hoy." : "No quedan turnos por delante hoy."}</p>
      ) : (
        <ol className="inicio-linea">
          {proximos.slice(0, MAXIMO_EN_RESUMEN).map((t) => {
            const enCurso = t.status === "confirmed" && Date.parse(t.start_at) <= ahora;
            return (
              <li key={t.id} data-en-curso={enCurso}>
                <time dateTime={t.start_at}>{horaDe(t.start_at)}</time>
                <span className="inicio-datos">
                  <strong>{cliente(t)}</strong>
                  <span>
                    {t.service_name} · {t.professional_name}
                  </span>
                  {enCurso && <Pastilla tono="marca">En curso</Pastilla>}
                  {t.status === "pending" && <Pastilla tono="alerta">Por aprobar</Pastilla>}
                </span>
              </li>
            );
          })}
        </ol>
      )}
      {proximos.length > MAXIMO_EN_RESUMEN && (
        <p className="inicio-pie">Hay {proximos.length - MAXIMO_EN_RESUMEN} más en la agenda.</p>
      )}
    </Tarjeta>
  );
}

function Conteos({ datos }: { datos: Datos }) {
  const { deHoy, porResolver } = datos;
  return (
    <div className="inicio-conteos">
      <p>
        {deHoy.length === 1 ? "1 turno hoy" : `${deHoy.length} turnos hoy`} · {porResolver.length} para resolver
      </p>
      {deHoy.length > 0 && (
        <ul aria-label="Turnos de hoy por estado">
          {ESTADOS_TURNO.map((estado) => (
            <li key={estado}>
              <Pastilla>
                {CONTEO[estado]}: {deHoy.filter((t) => t.status === estado).length}
              </Pastilla>
            </li>
          ))}
        </ul>
      )}
      {deHoy.length >= LIMITE_TURNOS && <p>Se cuentan solo los primeros {LIMITE_TURNOS} turnos del día.</p>}
    </div>
  );
}

/** Resumen del día. Solo se monta con permiso para ver turnos, así que sin él no se pide nada. */
export function ResumenDelDia({ puedeAprobar }: { puedeAprobar: boolean }) {
  const [dia] = useState(hoy);
  // Cada acción confirmada sube la versión y todo el resumen se vuelve a pedir al servidor.
  const [version, setVersion] = useState(0);
  const [aviso, setAviso] = useState<{ texto: string; esError: boolean } | null>(null);
  const cargar = useCallback(
    () => cargarResumen(dia, puedeAprobar),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [dia, puedeAprobar, version],
  );
  const { carga, recargar } = useCarga(cargar);

  const alCambiar = useCallback<AlCambiar>((r, novedad) => {
    const hecho =
      novedad?.hecho ??
      (r?.status === "confirmed" ? "Turno aprobado." : r?.status === "cancelled" ? "Solicitud rechazada." : null);
    const texto = novedad?.error ?? ([hecho, avisoDeResultado(r)].filter(Boolean).join(" ") || null);
    setAviso(texto === null ? null : { texto, esError: novedad?.error !== undefined });
    setVersion((v) => v + 1);
  }, []);

  return (
    <ProveedorEnVuelo>
      <header className="inicio-cabecera">
        <div>
          <h1>Panel</h1>
          <p className="inicio-titulo">Hoy</p>
          <p className="inicio-fecha">{etiquetaDia(dia)}</p>
        </div>
        {puedeAprobar && (
          <Link className="ui-boton ui-boton-primario" to="/turnos">
            Nuevo turno
          </Link>
        )}
      </header>
      {aviso && (
        <p className="inicio-aviso" role={aviso.esError ? "alert" : "status"}>
          {aviso.texto}
        </p>
      )}
      {carga.estado === "cargando" && <EstadoCargando />}
      {carga.estado === "error" && <EstadoError mensaje={carga.mensaje} alReintentar={recargar} />}
      {carga.estado === "lista" && (
        <>
          <Conteos datos={carga.datos} />
          <div className="inicio-grilla">
            <ParaResolver datos={carga.datos} dia={dia} puedeAprobar={puedeAprobar} alCambiar={alCambiar} />
            <Proximos datos={carga.datos} />
          </div>
        </>
      )}
    </ProveedorEnVuelo>
  );
}
