import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { leerAgenda, listarEspera } from "../../api/agenda";
import { listarBloqueosEntre, listarTodasLasReglas, type Profesional } from "../../api/catalogo";
import { ESTADOS_TURNO, LIMITE_TURNOS, listarTurnos, type EstadoTurno, type Turno } from "../../api/turnos";
import { HojaDeMensajes, type TareaConMensajes } from "../../compartido/mensajes/HojaDeMensajes";
import { Boton } from "../../compartido/ui/Boton";
import type { Hueco } from "../../api/tiposDeHoy";
import { EstadoVacio } from "../../compartido/ui/Estados";
import { Hoja } from "../../compartido/ui/Hoja";
import { Chip } from "../../compartido/ui/Pastilla";
import { pedirCierre } from "../../compartido/salidas";
import { useCarga } from "../../compartido/useCarga";
import { useEnVuelo } from "../../compartido/turnos/enVuelo";
import type { Accion } from "../../compartido/turnos/AccionesTurno";
import type { AlCambiar } from "../../compartido/turnos/cambios";
import { DetalleHueco } from "./DetalleHueco";
import { DetalleTurno } from "./DetalleTurno";
import { ErrorDeAgenda, EsqueletoAgenda } from "./estadosAgenda";
import { diaDe, horaDe, hoy, numeroDeDia, rango, sumarDias, tituloDia } from "../../compartido/turnos/fechas";
import { GrillaDia, type Columna } from "./GrillaDia";
import { bloquesDelDia, limites, pxPorHora, quedoSinAtencion } from "./grilla";
import { huecosDelDia, type HuecoDeAgenda } from "./huecos";
import { ListaDeEspera } from "./ListaDeEspera";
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
  confirmed: "Agendado",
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
  // La hoja de WhatsApp abierta: recordatorio de un turno u ofrecimiento de un hueco.
  const [envio, setEnvio] = useState<{ tarea: TareaConMensajes; hueco: Hueco | null; marca: string } | null>(null);
  const [verEspera, setVerEspera] = useState(false);
  // Lo enviado en esta visita: se ve antes de que vuelva la agenda (y el servidor no lista los avisos de hueco).
  const [enviados, setEnviados] = useState<ReadonlySet<string>>(() => new Set());

  const { dias } = rango(dia, vista);
  const clave = [dias[0], vista, estado, profesionalId].join("|");

  const cargar = useCallback(
    async () => {
      const { desde, hasta } = rango(dia, vista);
      // Los huecos van en la vista de día y sin filtro de estado. Si fallan, los turnos se ven igual.
      const [turnos, libres] = await Promise.all([
        listarTurnos({
          desde,
          hasta,
          estados: estado ? [estado] : EN_AGENDA,
          ...(profesionalId ? { profesionalId } : {}),
        }),
        vista === "dia" && !estado ? leerAgenda(dia).catch(() => null) : undefined,
      ]);
      return { clave, turnos, libres };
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

  // Cuántos esperan, para el botón. Si no se puede saber, el botón va sin número (la hoja dice qué pasó).
  const contarEspera = useCallback(
    async () => (await listarEspera()).length,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [version],
  );
  const { carga: cargaEspera, recargar: recontarEspera } = useCarga(contarEspera);
  const enEspera = cargaEspera.estado === "lista" ? cargaEspera.datos : 0;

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
  const noAtienden = new Set(profesionales.filter((p) => !p.is_active).map((p) => p.id));
  const sinAtencion = (t: Turno) => quedoSinAtencion(t, noAtienden, ahora);

  const bloques = turnos ? bloquesDelDia(dia, turnos, cambiosMarcados, ahora) : [];
  const libres = turnos && carga.estado === "lista" ? carga.datos.libres : undefined;
  const huecos = libres
    ? huecosDelDia(dia, libres, ahora).filter((h) => !noAtienden.has(h.professional_id) && (!profesionalId || h.professional_id === profesionalId))
    : [];
  // Un día sin turnos muestra la grilla solo si hay un hueco que alguien espera.
  const hayGrilla = bloques.length > 0 || huecos.some((h) => h.personas_en_espera > 0);
  const columnas: Columna[] = elegibles
    .filter(
      (p) =>
        p.is_active || bloques.some((b) => b.turno.professional_id === p.id) || huecos.some((h) => h.professional_id === p.id),
    )
    .map((p) => ({
      id: p.id,
      nombre: p.name,
      noAtiende: !p.is_active,
      color: color(p.id),
      bloques: bloques.filter((b) => b.turno.professional_id === p.id),
      huecos: huecos.filter((h) => h.professional_id === p.id),
    }));
  const columnaActual =
    columnas.find((c) => c.id === columnaElegida) ?? columnas.find((c) => c.bloques.length > 0) ?? columnas[0];
  const visibles = enColumnas ? columnas : columnaActual ? [columnaActual] : [];

  const conocidos = new Map([...pedidos.nuevos, ...pedidos.cambios, ...(turnos ?? [])].map((t) => [t.id, t]));
  const enPanel = conPanel && vista === "dia";
  // Sin turnos que mirar (cargando, error o día vacío) el panel no ocupa lugar.
  const conTalonAlCostado = enPanel && hayGrilla;
  // Al costado va el talón que se tocó o, si no, el del primer hueco que alguien espera; sin ninguno, nada elegido.
  const tocado = elegido === null ? undefined : conocidos.get(elegido);
  const huecoTocado = elegido === null ? undefined : huecos.find((h) => h.clave === elegido);
  const huecoVisto = huecoTocado ?? (enPanel && !tocado ? huecos.find((h) => h.personas_en_espera > 0) : undefined);
  const { ocupados } = useEnVuelo();
  const detalle = huecoVisto ? undefined : tocado;
  const enHoja = !enPanel && (tocado !== undefined || huecoTocado !== undefined);
  // Si lo tocado dejó de estar (turno cancelado o movido, hueco ocupado), se olvida.
  if (elegido !== null && turnos !== null && pedidos.carga === "lista" && !tocado && !huecoTocado) setElegido(null);

  function mostrar(clave: string) {
    alOlvidarAviso();
    porElegir.current = true;
    setElegido(clave);
    if (clave === elegido) panel.current?.focus();
  }

  /** Lo que ya está a la vista no se cierra: no hay nada que preguntar. */
  function abrir(clave: string) {
    if (clave === (huecoVisto?.clave ?? detalle?.id)) mostrar(clave);
    else pedirCierre(() => mostrar(clave));
  }

  const elegir = (turno: Turno) => abrir(turno.id);
  const elegirHueco = (hueco: HuecoDeAgenda) => abrir(hueco.clave);

  /** La clave del ofrecimiento cambia si se suma gente: se puede volver a ofrecer. */
  const marcaDeHueco = (h: HuecoDeAgenda) => `${h.clave}|${h.personas_en_espera}`;

  function ofrecer(h: HuecoDeAgenda) {
    setElegido(h.clave);
    const { professional_id, professional_name, start_at, end_at, personas_en_espera } = h;
    setEnvio({
      tarea: { tipo: "hueco", cantidad: personas_en_espera, destinatarios: [] },
      hueco: { professional_id, professional_name, start_at, end_at, personas_en_espera },
      marca: marcaDeHueco(h),
    });
  }

  function recordar(turno: Turno) {
    setEnvio({
      tarea: {
        tipo: "confirmar",
        cantidad: 1,
        destinatarios: [
          {
            booking_id: turno.id,
            end_customer_id: turno.end_customer_id,
            customer_name: nombreCompleto(turno),
            service_name: turno.service_name,
            professional_name: turno.professional_name,
            start_at: turno.start_at,
            enviado: false,
            enviado_at: null,
          },
        ],
      },
      hueco: null,
      marca: turno.id,
    });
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

  const cambiarVista = (nueva: VistaAgenda) => pedirCierre(() => verVista(nueva));
  const irA = (nuevo: string) => pedirCierre(() => verDia(nuevo));

  function verVista(nueva: VistaAgenda) {
    alOlvidarAviso();
    setVista(nueva);
    guardarVistaAgenda(nueva);
    setElegido(null);
    setEnviados(new Set());
  }

  function verDia(nuevo: string) {
    alOlvidarAviso();
    setDia(nuevo);
    setElegido(null);
    setEnviados(new Set());
  }

  const paso = vista === "dia" ? 1 : 7;
  const esperan = pedidos.nuevos.length + pedidos.cambios.length;
  const [primero, ultimo] = [dias[0] ?? dia, dias[dias.length - 1] ?? dia];
  const cerrado = vista === "dia" && estaCerrado(horarios, dia, idsActivos);

  const talonDeHueco = huecoVisto && (
    <DetalleHueco
      key={huecoVisto.clave}
      hueco={huecoVisto}
      diaVisible={dia}
      puedeGestionar={puedeGestionar}
      avisada={enviados.has(marcaDeHueco(huecoVisto))}
      alOfrecer={() => ofrecer(huecoVisto)}
    />
  );
  const talon = detalle ? (
    <DetalleTurno
      key={detalle.id}
      recordatorioEnviado={detalle.recordatorio_enviado || enviados.has(detalle.id)}
      alRecordar={() => recordar(detalle)}
      alFallarNotas={(mensaje) => alCambiar(undefined, { error: mensaje })}

      turno={detalle}
      ahora={ahora}
      diaVisible={vista === "dia" ? dia : diaDe(detalle.start_at)}
      puedeGestionar={puedeGestionar}
      alCambiar={alCambiar}
      alHacer={alHacer}
      mensajeAbierto={envio !== null}
      sinAtencion={sinAtencion(detalle)}
      noAtiende={noAtienden.has(detalle.professional_id)}
    />
  ) : (
    talonDeHueco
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

  /** El aviso con su "Reintentar" desaparece cuando la carga sale bien: el foco pasa antes al título, que no se va. */
  function reintentar(accion: () => void) {
    titulo.current?.focus();
    accion();
  }

  function cuerpo() {
    if (carga.estado === "error") return <ErrorDeAgenda alReintentar={() => reintentar(recargar)} />;
    if (turnos === null) return <EsqueletoAgenda />;
    if (vista === "semana") {
      return (
        <Semana
          dias={semana()}
          hoy={hoy()}
          color={color}
          enColumnas={enColumnas}
          alElegirTurno={elegir}
          sinAtencion={sinAtencion}
          alElegirDia={(d) =>
            pedirCierre(() => {
              verDia(d);
              verVista("dia");
            })
          }
        />
      );
    }
    if (!hayGrilla) {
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
          limites={limites(atencion(horarios, dia, idsActivos), [...bloques, ...huecos])}
          pxHora={pxPorHora([...bloques, ...huecos])}
          ahora={ahora}
          elegido={huecoVisto?.clave ?? detalle?.id ?? null}
          alElegir={elegir}
          alElegirHueco={elegirHueco}
          sinAtencion={sinAtencion}
        />
      </>
    );
  }

  return (
    <section className="agenda" aria-label="Agenda">
      <div className="agenda-cabecera">
        <h1 ref={titulo} tabIndex={-1} data-foco-de-respaldo>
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
          <Boton variante="contorno" onClick={() => reintentar(pedidos.reintentar)}>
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
                const elegido = e.target.value;
                pedirCierre(() => {
                  alOlvidarAviso();
                  setProfesionalId(elegido);
                });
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
                const elegido = e.target.value as EstadoTurno | "";
                pedirCierre(() => {
                  alOlvidarAviso();
                  setEstado(elegido);
                });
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
        <Boton variante="contorno" className="agenda-espera" onClick={() => setVerEspera(true)}>
          {enEspera > 0 ? `Lista de espera (${enEspera})` : "Lista de espera"}
        </Boton>
      </div>
      {vista === "semana" && (
        <div className="agenda-opciones" role="group" aria-label="Equipo">
          <Chip
            seleccionado={profesionalId === ""}
            onClick={() =>
              pedirCierre(() => {
                alOlvidarAviso();
                setProfesionalId("");
              })
            }
          >
            Todo el equipo
          </Chip>
          {profesionales
            .filter((p) => p.is_active)
            .map((p) => (
              <Chip
                key={p.id}
                seleccionado={profesionalId === p.id}
                onClick={() =>
                  pedirCierre(() => {
                    alOlvidarAviso();
                    setProfesionalId(p.id);
                  })
                }
              >
                {p.name}
              </Chip>
            ))}
        </div>
      )}

      {libres === null && (
        <div className="agenda-franja agenda-franja-error">
          <p role="alert">No pudimos cargar los huecos libres.</p>
          <Boton variante="contorno" onClick={() => reintentar(recargar)}>
            Reintentar
          </Boton>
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
            {talon ?? <p>Tocá un turno o un hueco para verlo.</p>}
          </aside>
        )}
      </div>

      {enHoja && (detalle || huecoVisto) && (
        <Hoja
          // Otro turno u otro hueco es otra hoja.
          key={detalle?.id ?? huecoVisto?.clave}
          etiqueta={
            detalle
              ? `Turno de ${nombreCompleto(detalle)}${pideCambio(detalle) ? ": pide cambio de horario" : ""}`
              : `Hueco libre de ${horaDe(huecoVisto!.start_at)} a ${horaDe(huecoVisto!.end_at)} con ${huecoVisto!.professional_name}`
          }
          lateral
          bloqueada={detalle !== undefined && ocupados.has(detalle.id)}
          alCerrar={() =>
            pedirCierre(() => {
              if (detalle) alOlvidarAviso(detalle.id);
              setElegido(null);
            })
          }
        >
          {avisoEnHoja && aviso}
          {talon}
        </Hoja>
      )}
      {envio && (
        <HojaDeMensajes
          tarea={envio.tarea}
          hueco={envio.hueco}
          titulo={envio.tarea.tipo === "hueco" ? "Ofrecer este hueco" : "Mandar recordatorio"}
          alCerrar={() => setEnvio(null)}
          alCambiar={() => alCambiar(undefined)}
          alEnviar={(_clave, quedan) => {
            if (quedan === 0) setEnviados((antes) => new Set(antes).add(envio.marca));
          }}
        />
      )}
      {verEspera && (
        <ListaDeEspera
          puedeGestionar={puedeGestionar}
          alCambiar={() => alCambiar(undefined)}
          alCerrar={() => {
            setVerEspera(false);
            // La hoja pidió la lista de nuevo: pudo anotarse alguien.
            recontarEspera();
          }}
        />
      )}
    </section>
  );
}
