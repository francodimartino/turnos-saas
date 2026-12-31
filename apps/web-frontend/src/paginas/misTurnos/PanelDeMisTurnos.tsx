import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import type { Negocio } from "../../api/negocios";
import { ErrorApi } from "../../api/cliente";
import { cerrarSesion } from "../../api/sesion";
import { cancelarTurno, moverTurno, verMisTurnos, type TurnoCancelado, type TurnoPropio } from "../../api/turnos";
import { instanteDe, zonaValida } from "../../compartido/horarios/fechas";
import type { Horario } from "../../compartido/horarios/tipos";
import { AccesoConCodigo } from "../../compartido/acceso/AccesoConCodigo";
import { motivoDeNoVer, NoSabemos, type EstadoAlVerMisTurnos } from "../../compartido/NoSabemos";
import { Boton } from "../../compartido/ui/Boton";
import { mensajeAlCerrarSesion } from "../../compartido/mensajesDeError";
import { descripcion as texto, resultadoIncierto } from "../../compartido/turnos";
import { falloDeTurno, mensajeAlListar, NO_SE_GUARDO, type FalloDeTurno } from "./mensajes";
import { HojaDeTurno, type PanelDeTurno } from "./HojaDeTurno";
import { FilaAnterior, TarjetaDeTurno } from "./TarjetaDeTurno";
import "./misTurnos.css";

const SESION_VENCIDA = "Tu sesión venció. Pedí un código nuevo para seguir.";

type Lista =
  | { tipo: "cargando" }
  | { tipo: "sin_sesion" }
  | { tipo: "error"; mensaje: string }
  | { tipo: "listo"; turnos: readonly TurnoPropio[]; cancelados: readonly TurnoCancelado[] };

/** Qué se está haciendo con un turno: lo que muestra su hoja (el talón, la cancelación o el nuevo horario). */
interface Accion {
  turnoId: string;
  panel: PanelDeTurno;
}

/** Del más próximo al más lejano; a igual inicio, por id: el orden no depende de cómo los mande el servidor. */
function porInicio(turnos: readonly TurnoPropio[]): TurnoPropio[] {
  const ms = (t: TurnoPropio) => instanteDe(t.inicio)?.getTime() ?? Number.POSITIVE_INFINITY;
  return [...turnos].sort((a, b) => ms(a) - ms(b) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
}

const mismoInstante = (a: string | null, b: string) => a !== null && Date.parse(a) === Date.parse(b);

/** Con qué empieza la pantalla después de un cambio de persona: nada de la anterior, salvo lo que dice acá. */
interface Entrada {
  vuelta: number;
  /** Ya se sabe que no hay sesión: se muestra el ingreso, con su aviso, sin pedir los turnos. */
  sinSesion: boolean;
  aviso: string | null;
  /**
   * La hoja que estaba abierta cuando se perdió la sesión. Solo se reabre si la lista de quien entra trae ese mismo turno:
   * es la única forma segura de saber que es la misma persona.
   */
  pendiente: Accion | null;
}

/**
 * "Mis turnos" de un negocio: los turnos de la persona con sesión (mover, cancelar y cerrar sesión, y lo que no salió en los
 * últimos 7 días) o, sin sesión o con la sesión vencida, el ingreso por código. Si cancelar o mover no responde o el servidor
 * falla, se relee la lista y nunca se afirma que no se hizo.
 *
 * Cada vez que la persona puede cambiar (la sesión vence, "Salir" o un ingreso nuevo) la pantalla se vuelve a montar desde
 * cero: datos, errores, mensajes, formularios y pedidos en vuelo de antes desaparecen.
 */
export function PanelDeMisTurnos({ negocio }: { negocio: Negocio }) {
  const [entrada, setEntrada] = useState<Entrada>({ vuelta: 0, sinSesion: false, aviso: null, pendiente: null });
  const cambiar = useCallback((nueva: Omit<Entrada, "vuelta">) => setEntrada((e) => ({ ...nueva, vuelta: e.vuelta + 1 })), []);
  return <TurnosDeUnaPersona key={`${negocio.slug}:${entrada.vuelta}`} negocio={negocio} entrada={entrada} onCambioDePersona={cambiar} />;
}

function TurnosDeUnaPersona({ negocio, entrada, onCambioDePersona }: { negocio: Negocio; entrada: Entrada; onCambioDePersona: (nueva: Omit<Entrada, "vuelta">) => void }) {
  const slug = negocio.slug;
  const zona = zonaValida(negocio.zona_horaria);
  const [lista, setLista] = useState<Lista>(entrada.sinSesion ? { tipo: "sin_sesion" } : { tipo: "cargando" });
  /** `null`: no hay nada que pedir todavía (falta ingresar). */
  const [intento, setIntento] = useState<number | null>(entrada.sinSesion ? null : 0);
  const [accion, setAccion] = useState<Accion | null>(entrada.pendiente);
  const [errorDeAccion, setErrorDeAccion] = useState<{ turnoId: string; mensaje: string; sinSalida: boolean } | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [foco, setFoco] = useState(0);
  /** Lo que se pidió y no se sabe si se hizo (`inicio`: el horario pedido al mover; `null`: una cancelación). */
  const [duda, setDuda] = useState<{ turno: TurnoPropio; inicio: string | null } | null>(null);
  const pidieronFoco = (useLocation().state as Partial<EstadoAlVerMisTurnos> | null)?.enfocarTitulo === true;
  const titulo = useRef<HTMLHeadingElement>(null);
  /** Ya se vieron los turnos de alguien: si después no hay sesión, es un cambio de persona. */
  const vioTurnos = useRef(false);

  // Tras un cambio de persona el foco va al título: lo que lo tenía ya no existe.
  const vuelta = entrada.vuelta;
  useEffect(() => {
    if (vuelta > 0 || pidieronFoco) titulo.current?.focus();
  }, [vuelta, pidieronFoco]);
  const enCurso = useRef(false);
  const control = useRef<AbortController | null>(null);

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    return () => c.abort();
  }, []);

  // Terminado un pedido, el foco va al título: la tarjeta que lo abrió puede haber desaparecido.
  useEffect(() => {
    if (foco > 0) titulo.current?.focus();
  }, [foco]);

  // Los turnos de la persona: sin sesión el servidor responde 401 y eso es "hay que ingresar", no un error.
  useEffect(() => {
    if (intento === null) return;
    const c = new AbortController();
    verMisTurnos(slug, c.signal).then(
      ({ turnos, cancelados }) => {
        if (c.signal.aborted) return;
        vioTurnos.current = true;
        setLista({ tipo: "listo", turnos: porInicio(turnos), cancelados });
        // La hoja abierta de un turno que ya no está en la lista se cierra.
        setAccion((a) => (a !== null && turnos.some((t) => t.id === a.turnoId) ? a : null));
      },
      (e: unknown) => {
        if (c.signal.aborted) return;
        if (e instanceof ErrorApi && e.estado === 401) {
          if (vioTurnos.current) onCambioDePersona({ sinSesion: true, aviso: SESION_VENCIDA, pendiente: null });
          else setLista({ tipo: "sin_sesion" });
        } else setLista({ tipo: "error", mensaje: mensajeAlListar(e) });
      },
    );
    return () => c.abort();
  }, [slug, intento, onCambioDePersona]);

  const recargar = useCallback(() => setIntento((n) => (n ?? 0) + 1), []);

  /** Un solo pedido a la vez: el segundo toque llega antes de que los botones se deshabiliten y no hace nada. */
  const ejecutar = async (tarea: (senal: AbortSignal) => Promise<void>) => {
    const senal = control.current?.signal;
    if (enCurso.current || senal === undefined) return;
    enCurso.current = true;
    setOcupado(true);
    setErrorDeAccion(null);
    try {
      await tarea(senal);
    } finally {
      enCurso.current = false;
      if (!senal.aborted) setOcupado(false);
    }
  };

  const sesionVencida = (mensaje: string, pendiente: Accion | null) => onCambioDePersona({ sinSesion: true, aviso: mensaje, pendiente });

  const manejarFallo = (fallo: FalloDeTurno, turnoId: string) => {
    switch (fallo.tipo) {
      case "sesion":
        sesionVencida(fallo.mensaje, accion);
        break;
      case "fuera_de_plazo":
        // No se arregla con otro horario ni reintentando: queda el mensaje y cerrar el panel.
        setErrorDeAccion({ turnoId, mensaje: fallo.mensaje, sinSalida: true });
        break;
      case "actualizar":
        setAviso(fallo.mensaje);
        setAccion(null);
        recargar();
        break;
      case "elegir_otro":
        // El horario elegido no sirve: se limpia y se vuelven a pedir los horarios.
        setErrorDeAccion({ turnoId, mensaje: fallo.mensaje, sinSalida: false });
        setAccion((a) => (a !== null && a.panel.tipo === "mover" ? { ...a, panel: { tipo: "mover", elegido: null, version: a.panel.version + 1 } } : a));
        break;
      default:
        setErrorDeAccion({ turnoId, mensaje: fallo.mensaje, sinSalida: false });
    }
  };

  const terminar = (mensaje: string) => {
    setAviso(mensaje);
    setAccion(null);
    setErrorDeAccion(null);
    setFoco((n) => n + 1);
  };

  const avisoDeCambio = (r: { inicio: string; inicio_propuesto: string | null }, servicio: string) =>
    r.inicio_propuesto === null
      ? `Listo: tu turno de ${servicio} ahora es el ${texto(r.inicio, zona)}.`
      : `Pedimos mover tu turno de ${servicio} al ${texto(r.inicio_propuesto, zona)}. Tu turno sigue en su horario original (${texto(r.inicio, zona)}) hasta que el negocio responda.`;

  const dudaDe = (inicio: string | null) => (inicio === null ? "No pudimos confirmar si se canceló." : "No pudimos confirmar si se cambió.");

  /** Muestra la lista recién leída y lo que dice de un pedido sin respuesta. */
  const mostrarComoQuedo = (leido: Awaited<ReturnType<typeof verMisTurnos>>, turno: TurnoPropio, inicio: string | null) => {
    const sinSaber = dudaDe(inicio);
    setLista({ tipo: "listo", turnos: porInicio(leido.turnos), cancelados: leido.cancelados });
    const vigente = leido.turnos.find((t) => t.id === turno.id);
    if (inicio === null) {
      if (vigente !== undefined) terminar(`${sinSaber} Tu turno de ${turno.servicio} por ahora sigue agendado: esperá unos instantes antes de volver a intentar.`);
      else if (leido.cancelados.some((t) => t.id === turno.id && t.desenlace === "cancelado")) terminar(`Cancelaste tu turno de ${turno.servicio} del ${texto(turno.inicio, zona)}.`);
      else terminar(`${sinSaber} Ese turno ya no está entre los próximos.`);
    } else if (vigente === undefined) {
      terminar(`${sinSaber} Ese turno ya no está entre los próximos.`);
    } else if (mismoInstante(vigente.inicio, inicio) || mismoInstante(vigente.inicio_propuesto, inicio)) {
      terminar(avisoDeCambio(vigente, turno.servicio));
    } else {
      terminar(`${sinSaber} Tu turno de ${turno.servicio} por ahora sigue el ${texto(vigente.inicio, zona)}.`);
    }
  };

  /** Si la lista prueba que el pedido se hizo. */
  const quedoHecho = (leido: Awaited<ReturnType<typeof verMisTurnos>>, turno: TurnoPropio, inicio: string | null) =>
    inicio === null
      ? leido.cancelados.some((t) => t.id === turno.id && t.desenlace === "cancelado")
      : leido.turnos.some((t) => t.id === turno.id && (mismoInstante(t.inicio, inicio) || mismoInstante(t.inicio_propuesto, inicio)));

  /**
   * El pedido pudo haberse hecho: se relee la lista y, si no lo prueba, se dice que no se sabe. `aPedido`: la persona tocó
   * "Ver cómo quedó" y se le muestra lo que haya. Devuelve por qué no se pudo ver.
   */
  const releer = async (turno: TurnoPropio, inicio: string | null, senal: AbortSignal, aPedido = false): Promise<string | null> => {
    let leido;
    try {
      leido = await verMisTurnos(slug, senal);
    } catch (e) {
      if (senal.aborted) return null;
      if (e instanceof ErrorApi && e.estado === 401) {
        sesionVencida(`${dudaDe(inicio)} Tu sesión venció: pedí un código nuevo para ver cómo quedó.`, null);
        return null;
      }
      setAccion(null);
      setDuda({ turno, inicio });
      return motivoDeNoVer(e, mensajeAlListar(e));
    }
    if (senal.aborted) return null;
    if (!aPedido && !quedoHecho(leido, turno, inicio)) {
      setAccion(null);
      setDuda({ turno, inicio });
      return null;
    }
    setDuda(null);
    mostrarComoQuedo(leido, turno, inicio);
    return null;
  };

  const confirmarCancelar = (turno: TurnoPropio) =>
    ejecutar(async (senal) => {
      try {
        await cancelarTurno(slug, turno.id, senal);
      } catch (e) {
        if (senal.aborted) return;
        if (resultadoIncierto(e)) await releer(turno, null, senal);
        else manejarFallo(falloDeTurno(e, "cancelar"), turno.id);
        return;
      }
      if (senal.aborted) return;
      terminar(`Cancelaste tu turno de ${turno.servicio} del ${texto(turno.inicio, zona)}.`);
      recargar();
    });

  const confirmarMover = (turno: TurnoPropio, horario: Horario) =>
    ejecutar(async (senal) => {
      try {
        const r = await moverTurno(slug, turno.id, horario.inicio, senal);
        if (senal.aborted) return;
        terminar(avisoDeCambio(r.resultado === "pendiente_de_aprobacion" ? r : { inicio: r.inicio, inicio_propuesto: null }, turno.servicio));
        recargar();
      } catch (e) {
        if (senal.aborted) return;
        if (resultadoIncierto(e)) await releer(turno, horario.inicio, senal);
        else manejarFallo(falloDeTurno(e, "mover", NO_SE_GUARDO), turno.id);
      }
    });

  const alCerrarSesion = () =>
    ejecutar(async (senal) => {
      try {
        await cerrarSesion(slug, senal);
      } catch (e) {
        if (!senal.aborted) setAviso(mensajeAlCerrarSesion(e));
        return;
      }
      if (senal.aborted) return;
      onCambioDePersona({ sinSesion: true, aviso: "Cerraste tu sesión.", pendiente: null });
    });

  const abrir = (turno: TurnoPropio, tipo: PanelDeTurno["tipo"]) => {
    if (ocupado) return;
    setAviso(null);
    setErrorDeAccion(null);
    setAccion({ turnoId: turno.id, panel: tipo === "mover" ? { tipo, elegido: null, version: 0 } : { tipo } });
  };

  const abierto = lista.tipo === "listo" ? lista.turnos.find((t) => t.id === accion?.turnoId) : undefined;

  return (
    <section className="mis-turnos" aria-labelledby="mis-turnos-titulo">
      <h2 id="mis-turnos-titulo" ref={titulo} tabIndex={-1} data-foco-de-respaldo>
        Mis turnos
      </h2>

      {aviso !== null && (
        <p role="status" className="aviso-resultado">
          {aviso}
        </p>
      )}

      {lista.tipo === "cargando" && (
        <div role="status" aria-busy="true" className="mis-turnos-cargando">
          <span className="solo-lectores">Cargando tus turnos…</span>
          <div className="esqueleto esqueleto-turno" aria-hidden="true" />
          <div className="esqueleto esqueleto-turno" aria-hidden="true" />
        </div>
      )}

      {lista.tipo === "error" && (
        <>
          <h3 className="mis-turnos-trabado">Algo se trabó.</h3>
          <p role="alert" className="mensaje-error">
            {lista.mensaje}
          </p>
          <Boton
            onClick={() => {
              titulo.current?.focus();
              setLista({ tipo: "cargando" });
              recargar();
            }}
          >
            Reintentar
          </Boton>
        </>
      )}

      {lista.tipo === "sin_sesion" && (
        <AccesoConCodigo
          slug={slug}
          introduccion="Poné tu email y te mandamos un código."
          aviso={entrada.aviso}
          onSesion={() => onCambioDePersona({ sinSesion: false, aviso: null, pendiente: accion })}
        />
      )}

      {duda !== null && lista.tipo === "listo" && (
        <NoSabemos que={duda.inicio === null ? "baja" : "cambio"} estilo="panel" onVer={(senal) => releer(duda.turno, duda.inicio, senal, true)} />
      )}

      {duda === null && lista.tipo === "listo" && (
        <>
          {lista.turnos.length === 0 ? (
            <p>No tenés turnos por venir.</p>
          ) : (
            <ul className="lista-turnos" aria-label="Próximos turnos">
              {lista.turnos.map((turno) => (
                <TarjetaDeTurno key={turno.id} turno={turno} zona={zona} ocupado={ocupado} onVer={() => abrir(turno, "ver")} />
              ))}
            </ul>
          )}
          {lista.cancelados.length > 0 && (
            <>
              <h3 id="mis-turnos-anteriores">No se hicieron</h3>
              <ul className="lista-anteriores" aria-labelledby="mis-turnos-anteriores">
                {lista.cancelados.map((turno) => (
                  <FilaAnterior key={turno.id} turno={turno} zona={zona} />
                ))}
              </ul>
            </>
          )}
          <Link to={`/${slug}`} className="ui-boton ui-boton-primario">
            Sacar otro turno
          </Link>
          <div className="mis-turnos-salidas">
            <Link to={`/${slug}/mis-datos`} className="ui-enlace-suelto">
              Mis datos
            </Link>
            <button type="button" className="ui-boton ui-boton-enlace" disabled={ocupado} onClick={() => void alCerrarSesion()}>
              Salir
            </button>
          </div>
        </>
      )}

      {abierto !== undefined && accion !== null && (
        <HojaDeTurno
          key={abierto.id}
          slug={slug}
          turno={abierto}
          zona={zona}
          panel={accion.panel}
          ocupado={ocupado}
          mensaje={errorDeAccion?.turnoId === abierto.id ? errorDeAccion.mensaje : null}
          sinSalida={errorDeAccion?.turnoId === abierto.id && errorDeAccion.sinSalida}
          onAbrir={(tipo) => abrir(abierto, tipo)}
          onCerrar={() => {
            setAccion(null);
            setErrorDeAccion(null);
          }}
          onConfirmarCancelar={() => void confirmarCancelar(abierto)}
          onElegirHorario={(horario) => setAccion((a) => (a !== null && a.panel.tipo === "mover" ? { ...a, panel: { ...a.panel, elegido: horario } } : a))}
          onConfirmarMover={() => {
            if (accion.panel.tipo === "mover" && accion.panel.elegido !== null) void confirmarMover(abierto, accion.panel.elegido);
          }}
          onSesionVencida={() => sesionVencida(SESION_VENCIDA, accion)}
          onActualizar={(motivo) => {
            terminar(motivo);
            recargar();
          }}
        />
      )}
    </section>
  );
}
