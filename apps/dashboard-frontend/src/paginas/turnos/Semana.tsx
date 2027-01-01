import type { Turno } from "../../api/turnos";
import { clases } from "../../compartido/ui/clases";
import { diaDeColumna, horaDe } from "../../compartido/turnos/fechas";
import { nombreCompleto, nombreDePila, pideCambio } from "../../compartido/turnos/personas";
import { MarcaViene } from "./MarcaViene";

export interface DiaDeSemana {
  dia: string;
  turnos: Turno[];
  /** Pedidos (turnos nuevos y cambios) de ese día que esperan el OK. */
  esperan: number;
  cerrado: boolean;
  /** Horas reservadas sobre disponibles (0 a 1); `null` si no se puede saber. */
  ocupacion: number | null;
}

interface Props {
  dias: readonly DiaDeSemana[];
  hoy: string;
  /** Color de cada profesional por id. */
  color: (profesionalId: string) => number;
  enColumnas: boolean;
  alElegirTurno: (turno: Turno) => void;
  alElegirDia: (dia: string) => void;
  /** Turnos de quien ya no atiende. */
  sinAtencion?: (turno: Turno) => boolean;
}

const vacio = (d: DiaDeSemana) => (d.cerrado ? "Cerrado" : "Sin turnos");

function estado(t: Turno): string {
  if (t.status === "pending") return "por aprobar";
  if (t.status === "completed") return "completado";
  if (t.status === "cancelled") return "cancelado";
  return pideCambio(t) ? "pide cambio" : "";
}

/** Vista semanal: 7 columnas desde 768 px y 7 filas en el celular. */
export function Semana({ dias, hoy, color, enColumnas, alElegirTurno, alElegirDia, sinAtencion = () => false }: Props) {
  if (enColumnas) {
    return (
      <ul className="semana-columnas">
        {dias.map((d) => (
          <li key={d.dia} className={clases("semana-columna", d.dia === hoy && "semana-hoy")}>
            <h2>
              <button type="button" className="semana-titulo" onClick={() => alElegirDia(d.dia)}>
                {diaDeColumna(d.dia)}
                {d.dia === hoy && <span className="ui-solo-lectores"> (hoy)</span>}
              </button>
            </h2>
            {d.turnos.length === 0 ? (
              <p className="turno-meta">{vacio(d)}</p>
            ) : (
              <ul>
                {d.turnos.map((t) => (
                  <li key={t.id} data-color={color(t.professional_id)}>
                    <button
                      type="button"
                      className={clases(
                        "bloque",
                        `bloque-${t.status}`,
                        t.status === "pending" && "rayado-por-aprobar",
                        pideCambio(t) && "bloque-cambio",
                        sinAtencion(t) && "bloque-sin-atencion",
                      )}
                      onClick={() => alElegirTurno(t)}
                    >
                      <strong>{horaDe(t.start_at)}</strong>
                      <span>
                        {t.status === "confirmed" && t.cliente_confirmo && <MarcaViene />}
                        {nombreDePila(t) ?? nombreCompleto(t)}
                      </span>
                      {sinAtencion(t) && <span>Sin quién lo atienda · {t.service_name}</span>}
                      <span className="ui-solo-lectores"> con {t.professional_name}</span>
                      {estado(t) && <span className="ui-solo-lectores">, {estado(t)}</span>}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    );
  }

  return (
    <ul className="semana-filas">
      {dias.map((d) => (
        <li key={d.dia}>
          <button
            type="button"
            className={clases("semana-fila", d.dia === hoy && "semana-hoy")}
            onClick={() => alElegirDia(d.dia)}
          >
            <span className="semana-flecha" aria-hidden="true">
              ›
            </span>
            <span className="semana-fila-dia">
              {diaDeColumna(d.dia)}
              {d.dia === hoy && <span className="ui-solo-lectores"> (hoy)</span>}
            </span>
            <span className="turno-meta">
              {d.turnos.length === 0 ? vacio(d) : `${d.turnos.length} ${d.turnos.length === 1 ? "turno" : "turnos"}`}
              {d.esperan > 0 && ` · ${d.esperan} ${d.esperan === 1 ? "espera" : "esperan"} tu OK`}
            </span>
            <span className="semana-barra" aria-hidden="true">
              <span style={{ width: `${Math.round((d.ocupacion ?? 0) * 100)}%` }} />
            </span>
            {d.ocupacion !== null && <span className="ui-solo-lectores">, {Math.round(d.ocupacion * 100)} % ocupado</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}
