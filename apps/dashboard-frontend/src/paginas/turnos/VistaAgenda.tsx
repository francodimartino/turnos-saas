import type { CSSProperties, ReactNode } from "react";
import type { Turno } from "../../api/turnos";
import { Pastilla } from "../../compartido/ui/Pastilla";
import { clases } from "../../compartido/ui/clases";
import { columnas, minutosDelDia, ubicar, ventana } from "./disposicion";
import { diaDe, etiquetaDia, horaDe, hoy } from "./fechas";
import { ETIQUETA_ESTADO } from "./TablaTurnos";

/** Desde estas duraciones el bloque de la grilla tiene alto para mostrar el servicio y, además, el estado. */
const MINUTOS_CON_SERVICIO = 45;
const MINUTOS_CON_ESTADO = 60;

export const TONO_ESTADO: Record<Turno["status"], "alerta" | "marca" | "neutro" | "error"> = {
  pending: "alerta",
  confirmed: "marca",
  completed: "neutro",
  cancelled: "error",
};

export function Cliente({ turno }: { turno: Turno }) {
  if (turno.sin_cliente_identificable) return <em>sin cliente identificable</em>;
  return <>{turno.customer_name ?? "Sin nombre"}</>;
}

const hayCambio = (t: Turno) => t.starts_at_propuesto !== null && t.ends_at_propuesto !== null;

/** El instante actual, leído al dibujar: la marca de "ahora" se actualiza con cada recarga. */
const instante = () => new Date();

const variables = (v: Record<string, number>) => v as CSSProperties;

interface Seleccion {
  seleccionado: string | null;
  alSeleccionar: (id: string) => void;
}

interface PropsGrilla extends Seleccion {
  dia: string;
  turnos: readonly Turno[];
  profesionales: readonly { id: string; name: string }[];
}

/** Escritorio: una columna por profesional y los turnos ubicados por hora. */
export function Grilla({ dia, turnos, profesionales, seleccionado, alSeleccionar }: PropsGrilla) {
  const { desde, hasta } = ventana(turnos, dia);
  const horas = Array.from({ length: (hasta - desde) / 60 + 1 }, (_, i) => desde + i * 60);
  const ahoraIso = instante().toISOString();
  const ahora = minutosDelDia(ahoraIso, dia);
  const cols = columnas(turnos, profesionales);

  return (
    <div className="agenda-grilla" style={variables({ "--columnas": cols.length, "--minutos": hasta - desde })}>
      <div className="agenda-horas" aria-hidden="true">
        {horas.map((m) => (
          <span key={m} style={variables({ "--desde": m - desde })}>
            {String(m / 60).padStart(2, "0")}:00
          </span>
        ))}
      </div>
      {cols.map((c) => (
        <div key={c.id} className="agenda-columna" role="group" aria-label={c.nombre}>
          <div className="agenda-columna-cabecera">
            <span className="agenda-inicial" aria-hidden="true">
              {c.nombre.charAt(0).toUpperCase()}
            </span>
            <h4>{c.nombre}</h4>
          </div>
          <div className="agenda-columna-cuerpo">
            {ubicar(c.turnos, dia).map((u) => (
              <button
                key={u.turno.id}
                type="button"
                aria-pressed={u.turno.id === seleccionado}
                className={clases(
                  "agenda-turno",
                  `es-${u.turno.status}`,
                  u.hasta - u.desde < MINUTOS_CON_SERVICIO && "es-corto",
                  u.hasta - u.desde >= MINUTOS_CON_SERVICIO && u.hasta - u.desde < MINUTOS_CON_ESTADO && "es-medio",
                  hayCambio(u.turno) && "con-cambio",
                )}
                style={variables({
                  "--desde": u.desde - desde,
                  "--dura": u.hasta - u.desde,
                  "--carril": u.carril,
                  "--carriles": u.carriles,
                })}
                onClick={() => alSeleccionar(u.turno.id)}
              >
                <span className="agenda-turno-hora">
                  {horaDe(u.turno.start_at)} a {horaDe(u.turno.end_at)}
                </span>{" "}
                <span className="agenda-turno-cliente">
                  <Cliente turno={u.turno} />
                </span>{" "}
                <span className="agenda-turno-servicio">{u.turno.service_name}</span>{" "}
                <span className="agenda-turno-estado">{ETIQUETA_ESTADO[u.turno.status]}</span>
              </button>
            ))}
          </div>
        </div>
      ))}
      {dia === hoy() && ahora >= desde && ahora <= hasta && (
        <div className="agenda-ahora" aria-hidden="true" style={variables({ "--desde": ahora - desde })}>
          <span>{horaDe(ahoraIso)}</span>
        </div>
      )}
    </div>
  );
}

interface PropsLinea extends Seleccion {
  dia: string;
  turnos: readonly Turno[];
  /** Lo que se despliega debajo de la tarjeta (acciones y datos del turno elegido). */
  extra: (turno: Turno) => ReactNode;
}

/** Celular: los turnos del día en orden, como línea de tiempo. */
export function LineaDeTiempo({ dia, turnos, extra, seleccionado, alSeleccionar }: PropsLinea) {
  const ordenados = [...turnos].sort((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at));
  const ahora = instante();
  const siguiente =
    diaDe(ahora.toISOString()) === dia ? ordenados.find((t) => Date.parse(t.start_at) > ahora.getTime()) : undefined;

  return (
    <ol className="agenda-linea" aria-label={`Turnos del ${etiquetaDia(dia)}`}>
      {ordenados.map((t) => (
        <li key={t.id} className={clases("agenda-linea-item", `es-${t.status}`)}>
          {t === siguiente && (
            <span className="agenda-linea-ahora" aria-hidden="true">
              {horaDe(ahora.toISOString())}
            </span>
          )}
          <button
            type="button"
            className="agenda-tarjeta"
            aria-pressed={t.id === seleccionado}
            onClick={() => alSeleccionar(t.id)}
          >
            <span className="agenda-tarjeta-hora">
              <span>{horaDe(t.start_at)}</span> <span className="agenda-solo-lectura">a</span>{" "}
              <small>{horaDe(t.end_at)}</small>
            </span>
            <span className="agenda-tarjeta-datos">
              <strong>
                <Cliente turno={t} />
              </strong>
              <span>{t.service_name}</span>
              <span className="agenda-tarjeta-profesional">{t.professional_name}</span>
              <Pastilla tono={TONO_ESTADO[t.status]}>{ETIQUETA_ESTADO[t.status]}</Pastilla>
            </span>
          </button>
          {extra(t)}
        </li>
      ))}
    </ol>
  );
}
