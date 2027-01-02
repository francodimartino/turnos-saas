import { useRef, type CSSProperties } from "react";
import type { Turno } from "../../api/turnos";
import { clases } from "../../compartido/ui/clases";
import { useTituloAjustado } from "../../compartido/ui/useTituloAjustado";
import { diaDe, horaDe, minutosDelDia } from "../../compartido/turnos/fechas";
import { repartir, type Bloque } from "./grilla";
import { MarcaViene } from "./MarcaViene";
import type { HuecoDeAgenda } from "./huecos";
import type { Tramo } from "./horarios";
import { nombreBreve, pideCambio } from "../../compartido/turnos/personas";

export interface Columna {
  id: string;
  nombre: string;
  /** Quien ya no atiende: su columna lo dice. */
  noAtiende?: boolean;
  /** Color del profesional: 0 lila, 1 menta, 2 durazno. */
  color: number;
  bloques: Bloque[];
  huecos: HuecoDeAgenda[];
}

interface Props {
  dia: string;
  columnas: readonly Columna[];
  limites: Tramo;
  pxHora: number;
  ahora: number;
  elegido: string | null;
  alElegir: (turno: Turno) => void;
  alElegirHueco: (hueco: HuecoDeAgenda) => void;
  /** Turnos de quien ya no atiende. */
  sinAtencion?: (turno: Turno) => boolean;
}

/** Segunda línea del bloque: qué pasa con ese turno. */
function detalle({ turno, tipo }: Bloque, huerfano: boolean): string {
  if (tipo === "pedido") return "Pide pasar acá";
  if (huerfano) return `Sin quién lo atienda · ${turno.service_name}`;
  if (turno.status === "pending") return `Por aprobar · ${turno.service_name}`;
  if (turno.status === "completed") return `Hecho · ${turno.service_name}`;
  if (turno.status === "cancelled") return `Cancelado · ${turno.service_name}`;
  return pideCambio(turno) ? `⇄ Pide cambio · ${turno.service_name}` : turno.service_name;
}

/** Grilla del día: una columna por profesional y las horas a la izquierda. */
export function GrillaDia({ dia, columnas, limites: [apertura, cierre], pxHora, ahora, elegido, alElegir, alElegirHueco, sinAtencion = () => false }: Props) {
  const grilla = useRef<HTMLDivElement>(null);
  // Los nombres de las columnas son de cada negocio: uno que no entra se corta con guion.
  useTituloAjustado(grilla, ".grilla-columna h2");
  const px = (minutos: number) => (minutos / 60) * pxHora;
  const horas = Array.from({ length: (cierre - apertura) / 60 + 1 }, (_, i) => apertura / 60 + i);
  const minutoActual = minutosDelDia(dia, new Date(ahora).toISOString());
  const conAhora = diaDe(new Date(ahora).toISOString()) === dia && minutoActual >= apertura && minutoActual <= cierre;

  return (
    <div className="grilla-marco">
      <div ref={grilla} className="grilla" style={{ "--columnas": columnas.length } as CSSProperties}>
        <div className="grilla-horas" aria-hidden="true">
          {horas.map((h) => (
            <span key={h} style={{ top: px(h * 60 - apertura) }}>
              {h}
            </span>
          ))}
        </div>
        {columnas.map((c) => (
          <div key={c.id} role="group" aria-label={c.nombre} className="grilla-columna" data-color={c.color}>
            <h2>
              {c.nombre}
              {c.noAtiende && " · ya no atiende"}
            </h2>
            <div className="grilla-pista" style={{ height: px(cierre - apertura) }}>
              {horas.map((h) => (
                <span key={h} className="grilla-linea" aria-hidden="true" style={{ top: px(h * 60 - apertura) }} />
              ))}
              {conAhora && <span className="grilla-ahora" aria-hidden="true" style={{ top: px(minutoActual - apertura) }} />}
              <ul>
                {repartir(
                  [...c.bloques, ...c.huecos.map((h) => ({ tipo: "hueco" as const, desde: h.desde, hasta: h.hasta, hueco: h }))],
                  pxHora,
                ).map((b) => (
                  <li
                    key={b.tipo === "hueco" ? b.hueco.clave : `${b.tipo}-${b.turno.id}`}
                    style={{
                      top: px(b.desde - apertura) + 2,
                      height: Math.max(px(Math.min(b.hasta, cierre) - b.desde) - 4, 44),
                      left: `${(100 * b.carril) / b.carriles}%`,
                      width: `${100 / b.carriles}%`,
                    }}
                  >
                    {b.tipo === "hueco" ? (
                      <button
                        type="button"
                        className={clases("bloque", "bloque-hueco", b.hueco.personas_en_espera > 0 && "bloque-espera")}
                        aria-current={elegido === b.hueco.clave ? "true" : undefined}
                        onClick={() => alElegirHueco(b.hueco)}
                      >
                        <strong>Hueco libre</strong>
                        <span>
                          {b.hueco.personas_en_espera > 0 ? `${b.hueco.personas_en_espera} en lista de espera` : "Sin reservar"}
                        </span>
                        <span className="ui-solo-lectores">
                          {" "}
                          {horaDe(b.hueco.start_at)} a {horaDe(b.hueco.end_at)}
                        </span>
                      </button>
                    ) : (
                    <button
                      type="button"
                      className={clases(
                        "bloque",
                        b.tipo === "pedido" && "bloque-pedido",
                        b.tipo === "turno" && `bloque-${b.turno.status}`,
                        b.tipo === "turno" && b.turno.status === "pending" && "rayado-por-aprobar",
                        b.tipo === "turno" && pideCambio(b.turno) && "bloque-cambio",
                        b.tipo === "turno" && sinAtencion(b.turno) && "bloque-sin-atencion",
                      )}
                      aria-current={elegido === b.turno.id && b.tipo === "turno" ? "true" : undefined}
                      onClick={() => alElegir(b.turno)}
                    >
                      <strong>
                        {b.turno.status === "completed" && <span aria-hidden="true">✓ </span>}
                        {b.tipo === "turno" && b.turno.status === "confirmed" && b.turno.cliente_confirmo && <MarcaViene />}
                        {nombreBreve(b.turno)}
                      </strong>
                      <span>{detalle(b, sinAtencion(b.turno))}</span>
                      <span className="ui-solo-lectores">
                        {" "}
                        {horaDe(b.tipo === "pedido" ? (b.turno.starts_at_propuesto ?? "") : b.turno.start_at)}
                      </span>
                    </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
