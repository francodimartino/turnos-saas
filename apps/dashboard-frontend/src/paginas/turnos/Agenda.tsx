import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { listarBloqueosEntre, listarTodasLasReglas, type Profesional } from "../../api/catalogo";
import { ESTADOS_TURNO, LIMITE_TURNOS, listarTurnos, type EstadoTurno, type Turno } from "../../api/turnos";
import { Boton } from "../../compartido/ui/Boton";
import { EstadoVacio } from "../../compartido/ui/Estados";
import { Hoja } from "../../compartido/ui/Hoja";
import { Chip } from "../../compartido/ui/Pastilla";
import { useCarga } from "../../compartido/useCarga";
import type { Accion } from "../../compartido/turnos/AccionesTurno";
import type { AlCambiar } from "../../compartido/turnos/cambios";
import { DetalleTurno } from "./DetalleTurno";
import { ErrorDeAgenda, EsqueletoAgenda } from "./estadosAgenda";
import { diaDe, hoy, numeroDeDia, rango, sumarDias, tituloDia } from "../../compartido/turnos/fechas";
import { GrillaDia, type Columna } from "./GrillaDia";
import { bloquesDelDia, limites, pxPorHora } from "./grilla";
import { atencion, estaCerrado, ocupacion, type Horarios } from "./horarios";
import { nombreCompleto, pideCambio } from "../../compartido/turnos/personas";
import { guardarVistaAgenda, leerVistaAgenda, type VistaAgenda } from "./preferenciasLocales";
import { Semana } from "./Semana";
import { useAhora } from "../../compartido/turnos/useAhora";
import { DESDE_ESCRITORIO, DESDE_TABLETA, useMedio } from "./useMedio";
import type { Pedidos } from "../../compartido/turnos/usePedidos";

/** Los cancelados no ocupan lugar en la agenda: se ven eligiéndolos en el filtro. */
const EN_AGENDA: readonly EstadoTurno[] = ["pending", "confirmed", "completed"];

const ETIQUETA_FILTRO: Record<EstadoTurno, string> = {
  pending: "Pendiente de aprobación",
  confirmed: "Confirmado",
  cancelled: "Cancelado",
  completed: "Completado",
};

interface Props {
  profesionales: readonly Profesional[];
  puedeGestionar: boolean;
  version: number;
  alCambiar: AlCambiar;
  pedidos: Pedidos;
  /** El botón y la hoja del alta de turnos. */
  nuevoTurno: ReactNode;
  alAbrirAlta: () => void;
  alRevisar: () => void;
  /** Lo que se hizo o falló; `null` si otra hoja abierta lo está mostrando. */
  aviso: ReactNode;
  /** Turno del que habla el aviso, si habla de uno. */
  avisoDe: string | null;
  alOlvidarAviso: (soloDe?: string) => void;
}

export function Agenda(props: Props) {
  const { profesionales, puedeGestionar, version, alCambiar, pedidos, aviso, avisoDe, alOlvidarAviso } = props;
  const ahora = useAhora();
  const enColumnas = useMedio(DESDE_TABLETA);
  const conPanel = useMedio(DESDE_ESCRITORIO);
  const [dia, setDia] = useState(hoy);
  const [vista, setVista] = useState<VistaAgenda>(leerVistaAgenda);
  const [profesionalId, setProfesionalId] = useState("");
  const [estado, setEstado] = useState<EstadoTurno | "">("");
  const [columnaElegida, setColumnaElegida] = useState("");
  const [elegido, setElegido] = useState<string | null>(null);
  const [enfocarAviso, setEnfocarAviso] = useState(0);
  const [enfocarPanel, setEnfocarPanel] = useState(0);
  const panel = useRef<HTMLElement>(null);
  const titulo = useRef<HTMLHeadingElement>(null);
  const cajaAviso = useRef<HTMLDivElement>(null);
  const porElegir = useRef(false);

  const { dias } = rango(dia, vista);
  const clave = [dias[0], vista, estado, profesionalId].join("|");

  const cargar = useCallback(
    async () => {
      const { desde, hasta } = rango(dia, vista);
      const turnos = await listarTurnos({
        desde,
        hasta,
        estados: estado ? [estado] : EN_AGENDA,
        ...(profesionalId ? { profesionalId } : {}),
      });
      return { clave, turnos };
    },
    // `version` fuerza la recarga tras un cambio hecho en otra parte de la pantalla.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [clave, version],
  );
  const { carga, recargar } = useCarga(cargar);

  // Sin horarios la agenda igual funciona: no marca días cerrados ni ocupación.
  const cargarHorarios = useCallback(async (): Promise<Horarios & { fallo: boolean }> => {
    const { desde, hasta } = rango(dia, vista);
    try {
      const [reglas, bloqueos] = await Promise.all([listarTodasLasReglas(), listarBloqueosEntre(desde, hasta)]);
      return { reglas, bloqueos, fallo: false };
    } catch {
      return { reglas: [], bloqueos: [], fallo: true };
    }
  }, [dia, vista]);
  const { carga: cargaHorarios } = useCarga(cargarHorarios);
  const horarios = cargaHorarios.estado === "lista" ? cargaHorarios.datos : { reglas: [], bloqueos: [], fallo: false };

  useEffect(() => {
    if (enfocarAviso > 0) (cajaAviso.current ?? titulo.current)?.focus();
  }, [enfocarAviso]);
  useEffect(() => {
    if (enfocarPanel > 0) panel.current?.focus();
  }, [enfocarPanel]);
  useEffect(() => {
    if (porElegir.current && panel.current) panel.current.focus();
    porElegir.current = false;
  }, [elegido]);

  // Mientras llega lo nuevo no se dibuja lo de otro día o filtro.
  const turnos = carga.estado === "lista" && carga.datos.clave === clave ? carga.datos.turnos : null;
  const cambios = pedidos.cambios.filter((t) => !profesionalId || t.professional_id === profesionalId);
  // Los filtros de estado no aplican a los horarios pedidos: solo se marcan mirando todo o los confirmados.
  const cambiosMarcados = estado === "" || estado === "confirmed" ? cambios : [];

  const color = (id: string) => Math.max(0, profesionales.findIndex((p) => p.id === id)) % 3;
  const elegibles = profesionales.filter((p) => !profesionalId || p.id === profesionalId);
  const activos = elegibles.filter((p) => p.is_active);
  const idsActivos = activos.map((p) => p.id);

  const bloques = turnos ? bloquesDelDia(dia, turnos, cambiosMarcados, ahora) : [];
  const columnas: Columna[] = elegibles
    .filter((p) => p.is_active || bloques.some((b) => b.turno.professional_id === p.id))
    .map((p) => ({
      id: p.id,
      nombre: p.name,
      color: color(p.id),
      bloques: bloques.filter((b) => b.turno.professional_id === p.id),
    }));
  const columnaActual =
    columnas.find((c) => c.id === columnaElegida) ?? columnas.find((c) => c.bloques.length > 0) ?? columnas[0];
  const visibles = enColumnas ? columnas : columnaActual ? [columnaActual] : [];

  const conocidos = new Map([...pedidos.nuevos, ...pedidos.cambios, ...(turnos ?? [])].map((t) => [t.id, t]));
  const enPanel = conPanel && vista === "dia";
  // Sin turnos que mirar (cargando, error o día vacío) el panel no ocupa lugar.
  const conTalonAlCostado = enPanel && bloques.length > 0;
  // Al costado siempre hay un talón: el que se tocó o, si no, el próximo del día.
  const proximo = bloques.find((b) => b.tipo === "turno" && b.turno.status !== "completed" && b.hasta > 0 && Date.parse(b.turno.end_at) > ahora);
  const tocado = elegido === null ? undefined : conocidos.get(elegido);
  const detalle = tocado ?? (enPanel ? proximo?.turno : undefined);
  const enHoja = !enPanel && tocado !== undefined;
  // Si el turno tocado dejó de estar (cancelado, movido a otro día), se olvida.
  if (elegido !== null && turnos !== null && pedidos.carga === "lista" && !tocado) setElegido(null);

  function elegir(turno: Turno) {
    alOlvidarAviso();
    porElegir.current = true;
    setElegido(turno.id);
    if (turno.id === elegido) panel.current?.focus();
  }

  function alHacer(accion: Accion) {
    if (accion === "completar") {
      // El talón queda abierto con su sello y sin botones: en el panel, el foco se queda en él (la hoja lo maneja sola).
      if (enPanel) setEnfocarPanel((n) => n + 1);
      return;
    }
    if (!enPanel) setElegido(null);
    setEnfocarAviso((n) => n + 1);
  }

  /** Al actuar sobre el turno que el panel muestra por defecto, queda elegido: no salta a otro mientras tanto. */
  function alActuar() {
    if (enPanel && detalle) setElegido(detalle.id);
  }

  function cambiarVista(nueva: VistaAgenda) {
    alOlvidarAviso();
    setVista(nueva);
    guardarVistaAgenda(nueva);
    setElegido(null);
  }

  function irA(nuevo: string) {
    alOlvidarAviso();
    setDia(nuevo);
    setElegido(null);
  }

  const paso = vista === "dia" ? 1 : 7;
  const esperan = pedidos.nuevos.length + pedidos.cambios.length;
  const [primero, ultimo] = [dias[0] ?? dia, dias[dias.length - 1] ?? dia];
  const cerrado = vista === "dia" && estaCerrado(horarios, dia, idsActivos);

  const talon = detalle && (
    <DetalleTurno
      turno={detalle}
      ahora={ahora}
      diaVisible={vista === "dia" ? dia : diaDe(detalle.start_at)}
      puedeGestionar={puedeGestionar}
      alCambiar={alCambiar}
      alActuar={alActuar}
      alHacer={alHacer}
    />
  );
  // Dentro de la hoja solo va lo que habla de su turno; lo demás queda en la página.
  const avisoEnHoja = enHoja && avisoDe === detalle?.id;
  const avisoEnPagina = !avisoEnHoja && aviso;

  const semana = () =>
    dias.map((d) => {
      const delDia = (turnos ?? []).filter((t) => diaDe(t.start_at) === d);
      const esperanEseDia = puedeGestionar
        ? delDia.filter((t) => t.status === "pending").length + cambios.filter((t) => diaDe(t.start_at) === d).length
        : 0;
      const reservados = delDia
        .filter((t) => t.status !== "cancelled")
        .reduce((total, t) => total + (Date.parse(t.end_at) - Date.parse(t.start_at)) / 60_000, 0);
      return {
        dia: d,
        turnos: [...delDia].sort((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at)),
        esperan: esperanEseDia,
        cerrado: estaCerrado(horarios, d, idsActivos),
        ocupacion: ocupacion(horarios, d, idsActivos, reservados),
      };
    });

  function cuerpo() {
    if (carga.estado === "error") return <ErrorDeAgenda alReintentar={recargar} />;
    if (turnos === null) return <EsqueletoAgenda />;
    if (vista === "semana") {
      return (
        <Semana
          dias={semana()}
          hoy={hoy()}
          color={color}
          enColumnas={enColumnas}
          alElegirTurno={elegir}
          alElegirDia={(d) => {
            irA(d);
            cambiarVista("dia");
          }}
        />
      );
    }
    if (bloques.length === 0) {
      if (estado) return <EstadoVacio titulo="No hay turnos con ese estado." />;
      if (cerrado) return <EstadoVacio titulo={dia === hoy() ? "Hoy no abrís." : "Ese día no abrís."} />;
      return (
        <EstadoVacio
          titulo="Nadie todavía."
          accion={puedeGestionar && <Boton onClick={props.alAbrirAlta}>Nuevo turno</Boton>}
        />
      );
    }
    return (
      <>
        {!enColumnas && columnas.length > 1 && (
          <div className="agenda-opciones" role="group" aria-label="Profesional a la vista">
            {columnas.map((c) => (
              <Chip key={c.id} seleccionado={c.id === columnaActual?.id} onClick={() => setColumnaElegida(c.id)}>
                {c.nombre}
              </Chip>
            ))}
          </div>
        )}
        <GrillaDia
          dia={dia}
          columnas={visibles}
          limites={limites(atencion(horarios, dia, idsActivos), bloques)}
          pxHora={pxPorHora(bloques)}
          ahora={ahora}
          elegido={detalle?.id ?? null}
          alElegir={elegir}
        />
      </>
    );
  }

  return (
    <section className="agenda" aria-label="Agenda">
      <div className="agenda-cabecera">
        <h1 ref={titulo} tabIndex={-1}>
          {vista === "dia" ? (
            <>
              {tituloDia(dia)}, <span className="voz">turno por turno</span>
            </>
          ) : (
            <>
              Semana{" "}
              <span className="voz">
                del {numeroDeDia(primero)} al {numeroDeDia(ultimo)}
              </span>
            </>
          )}
        </h1>
        <div className="agenda-botones">
          <Boton variante="contorno" aria-label="Anterior" onClick={() => irA(sumarDias(dia, -paso))}>
            <span aria-hidden="true">‹</span>
          </Boton>
          <Boton variante="contorno" onClick={() => irA(hoy())}>
            Hoy
          </Boton>
          <Boton variante="contorno" aria-label="Siguiente" onClick={() => irA(sumarDias(dia, paso))}>
            <span aria-hidden="true">›</span>
          </Boton>
          {props.nuevoTurno}
        </div>
      </div>

      {avisoEnPagina && (
        <div ref={cajaAviso} tabIndex={-1}>
          {aviso}
        </div>
      )}

      {puedeGestionar && pedidos.error && (
        <div className="agenda-franja agenda-franja-error">
          <p role="alert">No pudimos cargar los pedidos. {pedidos.error}</p>
          <Boton variante="contorno" onClick={pedidos.reintentar}>
            Reintentar
          </Boton>
        </div>
      )}
      {puedeGestionar && esperan > 0 && (
        <div className="agenda-franja">
          <p>{esperan === 1 ? "1 pedido espera tu OK" : `${esperan} pedidos esperan tu OK`}</p>
          <Boton onClick={props.alRevisar}>Revisar</Boton>
        </div>
      )}

      <div className="agenda-barra">
        <div className="agenda-opciones" role="group" aria-label="Vista">
          <Chip seleccionado={vista === "dia"} onClick={() => cambiarVista("dia")}>
            Día
          </Chip>
          <Chip seleccionado={vista === "semana"} onClick={() => cambiarVista("semana")}>
            Semana
          </Chip>
        </div>
        <details className="agenda-filtros">
          <summary>Ir a una fecha o filtrar</summary>
          <div className="filtros">
            <label>
              Fecha
              <input type="date" value={dia} onChange={(e) => e.target.value && irA(e.target.value)} />
            </label>
            <label>
              Profesional
              <select value={profesionalId} onChange={(e) => {
                alOlvidarAviso();
                setProfesionalId(e.target.value);
              }}>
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
              <select value={estado} onChange={(e) => {
                alOlvidarAviso();
                setEstado(e.target.value as EstadoTurno | "");
              }}>
                <option value="">Todos menos cancelados</option>
                {ESTADOS_TURNO.map((e) => (
                  <option key={e} value={e}>
                    {ETIQUETA_FILTRO[e]}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </details>
      </div>
      {vista === "semana" && (
        <div className="agenda-opciones" role="group" aria-label="Equipo">
          <Chip
            seleccionado={profesionalId === ""}
            onClick={() => {
              alOlvidarAviso();
              setProfesionalId("");
            }}
          >
            Todo el equipo
          </Chip>
          {profesionales
            .filter((p) => p.is_active)
            .map((p) => (
              <Chip
                key={p.id}
                seleccionado={profesionalId === p.id}
                onClick={() => {
                  alOlvidarAviso();
                  setProfesionalId(p.id);
                }}
              >
                {p.name}
              </Chip>
            ))}
        </div>
      )}

      {horarios.fallo && <p className="turno-meta">No pudimos cargar los horarios de atención.</p>}
      {turnos && turnos.length >= LIMITE_TURNOS && (
        <p>Se muestran los primeros {LIMITE_TURNOS} turnos: acotá el filtro para ver el resto.</p>
      )}

      <div className={conTalonAlCostado ? "agenda-cuerpo agenda-con-panel" : "agenda-cuerpo"}>
        <div>{cuerpo()}</div>
        {conTalonAlCostado && (
          <aside ref={panel} className="agenda-panel" aria-label="El talón que tocaste" tabIndex={-1}>
            <p className="agenda-panel-rotulo">El talón que tocaste</p>
            {talon ?? <p>Tocá un turno para ver su talón.</p>}
          </aside>
        )}
      </div>

      {enHoja && detalle && (
        <Hoja
          etiqueta={`Turno de ${nombreCompleto(detalle)}${pideCambio(detalle) ? ": pide cambio de horario" : ""}`}
          lateral
          alCerrar={() => {
            alOlvidarAviso(detalle.id);
            setElegido(null);
          }}
        >
          {avisoEnHoja && aviso}
          {talon}
        </Hoja>
      )}
    </section>
  );
}
