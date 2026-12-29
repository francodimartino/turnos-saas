import { useCallback, useState } from "react";
import { ESTADOS_TURNO, listarTurnos, LIMITE_TURNOS, type EstadoTurno, type Turno } from "../../api/turnos";
import type { Profesional } from "../../api/catalogo";
import { Estado } from "../../compartido/Estado";
import { useCarga } from "../../compartido/useCarga";
import { AccionesTurno } from "./AccionesTurno";
import type { AlCambiar } from "./cambios";
import { DatosTurno, Vencimiento } from "./DetalleTurno";
import { turnoPorDefecto } from "./disposicion";
import { diaDe, etiquetaDia, hoy, rango, sumarDias, type Vista } from "./fechas";
import { CambioPendiente, ETIQUETA_ESTADO } from "./TablaTurnos";
import { useEsCelular } from "./useEsCelular";
import { Grilla, LineaDeTiempo } from "./VistaAgenda";
import "./agenda.css";

interface Props {
  profesionales: readonly Profesional[];
  puedeGestionar: boolean;
  version: number;
  alCambiar: AlCambiar;
}

/** Turnos agrupados por día. */
function porDia(turnos: readonly Turno[], diasDelRango: readonly string[]) {
  // Un turno que arranca antes del rango pero lo pisa se muestra bajo su día de inicio.
  const dias = [...new Set([...diasDelRango, ...turnos.map((t) => diaDe(t.start_at))])].sort();
  return dias.map((dia) => ({ dia, delDia: turnos.filter((t) => diaDe(t.start_at) === dia) }));
}

interface PropsDeTurnos {
  turnos: readonly Turno[];
  dias: readonly string[];
  profesionales: readonly { id: string; name: string }[];
  puedeGestionar: boolean;
  alCambiar: AlCambiar;
}

function TurnosDelRango({ turnos, dias, profesionales, puedeGestionar, alCambiar }: PropsDeTurnos) {
  const celular = useEsCelular();
  const [elegido, setElegido] = useState<string | null>(null);
  // Las acciones de un turno ya abierto quedan montadas (ocultas): si se elige otro mientras esperan al servidor,
  // el error o la confirmación a medias no se pierden.
  const [abiertos, setAbiertos] = useState<readonly string[]>([]);

  // Se fija el turno elegido: una acción que le cambia el estado no hace saltar la selección a otro.
  const vigente = turnos.some((t) => t.id === elegido) ? elegido : turnoPorDefecto(turnos);
  if (vigente !== elegido) setElegido(vigente);
  if (vigente !== null && !abiertos.includes(vigente)) setAbiertos([...abiertos, vigente]);

  const acciones = (t: Turno) =>
    puedeGestionar &&
    abiertos.includes(t.id) && (
      <div key={t.id} hidden={t.id !== vigente}>
        <AccionesTurno turno={t} alCambiar={alCambiar} />
      </div>
    );
  const turnoElegido = turnos.find((t) => t.id === vigente);
  const seleccion = { seleccionado: vigente, alSeleccionar: setElegido };

  return (
    <div className="agenda-cuerpo">
      <div className="agenda-dias">
        {porDia(turnos, dias).map(({ dia, delDia }) => (
          <div key={dia} className="dia-agenda">
            <h3>{etiquetaDia(dia)}</h3>
            {delDia.length === 0 ? (
              <p className="agenda-vacia">Sin turnos.</p>
            ) : celular ? (
              <LineaDeTiempo
                dia={dia}
                turnos={delDia}
                {...seleccion}
                extra={(t) => (
                  <>
                    {t.id === vigente && <Vencimiento turno={t} />}
                    {t.id === vigente && t.starts_at_propuesto !== null && t.ends_at_propuesto !== null && (
                      <CambioPendiente turno={t} />
                    )}
                    {acciones(t)}
                  </>
                )}
              />
            ) : (
              <Grilla dia={dia} turnos={delDia} profesionales={profesionales} {...seleccion} />
            )}
          </div>
        ))}
      </div>
      {!celular && turnoElegido && (
        <aside className="agenda-detalle" aria-label="Detalle del turno">
          <DatosTurno turno={turnoElegido} />
          {turnos.map(acciones)}
        </aside>
      )}
    </div>
  );
}

export function Agenda({ profesionales, puedeGestionar, version, alCambiar }: Props) {
  const [dia, setDia] = useState(hoy);
  const [vista, setVista] = useState<Vista>("dia");
  const [profesionalId, setProfesionalId] = useState("");
  const [estado, setEstado] = useState<EstadoTurno | "">("");
  const { desde, hasta, dias } = rango(dia, vista);

  const cargar = useCallback(
    () =>
      listarTurnos({
        desde,
        hasta,
        ...(estado ? { estados: [estado] } : {}),
        ...(profesionalId ? { profesionalId } : {}),
      }),
    // `version` fuerza la recarga tras un cambio hecho en otra parte de la pantalla.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [desde, hasta, estado, profesionalId, version],
  );
  const { carga, recargar } = useCarga(cargar);
  const paso = vista === "dia" ? 1 : 7;

  return (
    <section aria-label="Agenda" className="agenda">
      <h2>Agenda</h2>
      <div className="filtros">
        <button type="button" onClick={() => setDia(sumarDias(dia, -paso))}>
          Anterior
        </button>
        <button type="button" onClick={() => setDia(hoy())}>
          Hoy
        </button>
        <button type="button" onClick={() => setDia(sumarDias(dia, paso))}>
          Siguiente
        </button>
        <label>
          Fecha
          <input type="date" value={dia} onChange={(e) => e.target.value && setDia(e.target.value)} />
        </label>
        <label>
          Vista
          <select value={vista} onChange={(e) => setVista(e.target.value as Vista)}>
            <option value="dia">Día</option>
            <option value="semana">Semana</option>
          </select>
        </label>
        <label>
          Profesional
          <select value={profesionalId} onChange={(e) => setProfesionalId(e.target.value)}>
            <option value="">Todos</option>
            {profesionales.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Estado
          <select value={estado} onChange={(e) => setEstado(e.target.value as EstadoTurno | "")}>
            <option value="">Todos</option>
            {ESTADOS_TURNO.map((e) => (
              <option key={e} value={e}>
                {ETIQUETA_ESTADO[e]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <Estado carga={carga} reintentar={recargar}>
        {(turnos) => (
          <>
            {turnos.length >= LIMITE_TURNOS && (
              <p>Se muestran los primeros {LIMITE_TURNOS} turnos: acotá el filtro para ver el resto.</p>
            )}
            <TurnosDelRango
              turnos={turnos}
              dias={dias}
              profesionales={profesionales.filter((p) => p.is_active && (!profesionalId || p.id === profesionalId))}
              puedeGestionar={puedeGestionar}
              alCambiar={alCambiar}
            />
          </>
        )}
      </Estado>
    </section>
  );
}
