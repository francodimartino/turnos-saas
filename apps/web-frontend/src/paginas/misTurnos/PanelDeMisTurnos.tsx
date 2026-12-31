import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { Negocio } from "../../api/negocios";
import { ErrorApi } from "../../api/cliente";
import { cerrarSesion } from "../../api/sesion";
import { cancelarTurno, moverTurno, verMisTurnos, type TurnoCancelado, type TurnoPropio } from "../../api/turnos";
import { instanteDe, zonaValida } from "../../compartido/horarios/fechas";
import type { Horario } from "../../compartido/horarios/tipos";
import { AccesoConCodigo } from "../../compartido/acceso/AccesoConCodigo";
import { Boton } from "../../compartido/ui/Boton";
import { mensajeAlCerrarSesion } from "../../compartido/mensajesDeError";
import { descripcion as texto, resultadoIncierto } from "../../compartido/turnos";
import { falloDeTurno, mensajeAlListar, type FalloDeTurno } from "./mensajes";
import { HojaDeTurno, type PanelDeTurno } from "./HojaDeTurno";
import { FilaAnterior, TarjetaDeTurno } from "./TarjetaDeTurno";
import "./misTurnos.css";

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

/**
 * "Mis turnos" de un negocio: los turnos de la persona con sesión (mover, cancelar y cerrar sesión, y lo que no salió en los últimos 7 días) o, sin sesión o con la
 * sesión vencida, el ingreso por código. Si la sesión vence en medio de una acción, se pide el código y al volver la misma
 * hoja sigue abierta: no se pierde qué se estaba haciendo (nada se confirma solo). Si cancelar o mover no responde o el
 * servidor falla, se relee la lista y nunca se afirma que no se hizo.
 */
export function PanelDeMisTurnos({ negocio }: { negocio: Negocio }) {
  const slug = negocio.slug;
  const zona = zonaValida(negocio.zona_horaria);
  const [lista, setLista] = useState<Lista>({ tipo: "cargando" });
  const [intento, setIntento] = useState(0);
  const [accion, setAccion] = useState<Accion | null>(null);
  const [errorDeAccion, setErrorDeAccion] = useState<{ turnoId: string; mensaje: string; sinSalida: boolean } | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [avisoDeIngreso, setAvisoDeIngreso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [foco, setFoco] = useState(0);
  const titulo = useRef<HTMLHeadingElement>(null);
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
    const c = new AbortController();
    verMisTurnos(slug, c.signal).then(
      ({ turnos, cancelados }) => {
        if (c.signal.aborted) return;
        setLista({ tipo: "listo", turnos: porInicio(turnos), cancelados });
        // La hoja abierta de un turno que ya no está en la lista se cierra.
        setAccion((a) => (a !== null && turnos.some((t) => t.id === a.turnoId) ? a : null));
      },
      (e: unknown) => {
        if (c.signal.aborted) return;
        if (e instanceof ErrorApi && e.estado === 401) setLista({ tipo: "sin_sesion" });
        else setLista({ tipo: "error", mensaje: mensajeAlListar(e) });
      },
    );
    return () => c.abort();
  }, [slug, intento]);

  const recargar = useCallback(() => setIntento((n) => n + 1), []);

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

  const sesionVencida = useCallback((mensaje: string) => {
    setAvisoDeIngreso(mensaje);
    setAviso(null);
    setLista({ tipo: "sin_sesion" });
  }, []);

  const manejarFallo = (fallo: FalloDeTurno, turnoId: string) => {
    switch (fallo.tipo) {
      case "sesion":
        sesionVencida(fallo.mensaje);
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

  /** El pedido pudo haberse hecho: se relee la lista para saber cómo quedó (`inicio`: el horario pedido al mover). */
  const releer = async (turno: TurnoPropio, inicio: string | null, senal: AbortSignal) => {
    const duda = inicio === null ? "No pudimos confirmar si se canceló." : "No pudimos confirmar si se cambió.";
    let leido;
    try {
      leido = await verMisTurnos(slug, senal);
    } catch (e) {
      if (senal.aborted) return;
      if (e instanceof ErrorApi && e.estado === 401) sesionVencida(`${duda} Tu sesión venció: pedí un código nuevo para ver cómo quedó.`);
      else setLista({ tipo: "error", mensaje: `${duda} Revisá tu conexión y fijate cómo quedó antes de volver a intentar.` });
      setAccion(null);
      return;
    }
    if (senal.aborted) return;
    setLista({ tipo: "listo", turnos: porInicio(leido.turnos), cancelados: leido.cancelados });
    const vigente = leido.turnos.find((t) => t.id === turno.id);
    if (inicio === null) {
      if (vigente !== undefined) terminar(`${duda} Tu turno de ${turno.servicio} por ahora sigue agendado: esperá unos instantes antes de volver a intentar.`);
      else if (leido.cancelados.some((t) => t.id === turno.id && t.desenlace === "cancelado")) terminar(`Cancelaste tu turno de ${turno.servicio} del ${texto(turno.inicio, zona)}.`);
      else terminar(`${duda} Ese turno ya no está entre los próximos.`);
    } else if (vigente === undefined) {
      terminar(`${duda} Ese turno ya no está entre los próximos.`);
    } else if (mismoInstante(vigente.inicio, inicio) || mismoInstante(vigente.inicio_propuesto, inicio)) {
      terminar(avisoDeCambio(vigente, turno.servicio));
    } else {
      terminar(`${duda} Tu turno de ${turno.servicio} por ahora sigue el ${texto(vigente.inicio, zona)}.`);
    }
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
        else manejarFallo(falloDeTurno(e, "mover"), turno.id);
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
      setAccion(null);
      setAvisoDeIngreso("Cerraste tu sesión.");
      setAviso(null);
      setLista({ tipo: "sin_sesion" });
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
          aviso={avisoDeIngreso}
          onSesion={() => {
            setAvisoDeIngreso(null);
            setLista({ tipo: "cargando" });
            recargar();
          }}
        />
      )}

      {lista.tipo === "listo" && (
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
              <h3 id="mis-turnos-anteriores">Anteriores</h3>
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
          onSesionVencida={() => sesionVencida("Tu sesión venció. Pedí un código nuevo para seguir.")}
          onActualizar={(motivo) => {
            terminar(motivo);
            recargar();
          }}
        />
      )}
    </section>
  );
}
