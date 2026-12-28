import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { Negocio } from "../../api/negocios";
import { ErrorApi } from "../../api/cliente";
import { cerrarSesion } from "../../api/sesion";
import { cancelarTurno, moverTurno, verMisTurnos, type TurnoPropio } from "../../api/turnos";
import { describirInstante, instanteDe, zonaValida } from "../../compartido/horarios/fechas";
import type { Horario } from "../../compartido/horarios/tipos";
import { AccesoConCodigo } from "../../compartido/acceso/AccesoConCodigo";
import { mensajeAlCerrarSesion } from "../../compartido/mensajesDeError";
import { falloDeTurno, mensajeAlListar, type FalloDeTurno } from "./mensajes";
import { TarjetaDeTurno, type PanelDeTurno } from "./TarjetaDeTurno";
import "./misTurnos.css";

type Lista =
  | { tipo: "cargando" }
  | { tipo: "sin_sesion" }
  | { tipo: "error"; mensaje: string }
  | { tipo: "listo"; turnos: readonly TurnoPropio[] };

/** Qué se está haciendo con un turno: el panel abierto (confirmar la cancelación o elegir el nuevo horario). */
interface Accion {
  turnoId: string;
  panel: PanelDeTurno;
}

/** Del más próximo al más lejano; a igual inicio, por id: el orden no depende de cómo los mande el servidor. */
function porInicio(turnos: readonly TurnoPropio[]): TurnoPropio[] {
  const ms = (t: TurnoPropio) => instanteDe(t.inicio)?.getTime() ?? Number.POSITIVE_INFINITY;
  return [...turnos].sort((a, b) => ms(a) - ms(b) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
}

function texto(iso: string, zona: string): string {
  const instante = instanteDe(iso);
  return instante === null ? "" : describirInstante(instante, zona);
}

/**
 * "Mis turnos" de un negocio: los turnos de la persona con sesión (mover, cancelar y cerrar sesión) o, sin sesión o con la
 * sesión vencida, el ingreso por código. Si la sesión vence en medio de una acción, se pide el código y al volver el mismo
 * panel sigue abierto: no se pierde qué se estaba haciendo (nada se confirma solo).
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
  const enCurso = useRef(false);
  const control = useRef<AbortController | null>(null);

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    return () => c.abort();
  }, []);

  // Los turnos de la persona: sin sesión el servidor responde 401 y eso es "hay que ingresar", no un error.
  useEffect(() => {
    const c = new AbortController();
    verMisTurnos(slug, c.signal).then(
      (turnos) => {
        if (c.signal.aborted) return;
        setLista({ tipo: "listo", turnos: porInicio(turnos) });
        // Un panel abierto de un turno que ya no está en la lista se cierra.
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

  const confirmarCancelar = (turno: TurnoPropio) =>
    ejecutar(async (senal) => {
      try {
        await cancelarTurno(slug, turno.id, senal);
      } catch (e) {
        if (!senal.aborted) manejarFallo(falloDeTurno(e, "cancelar"), turno.id);
        return;
      }
      if (senal.aborted) return;
      setAviso(`Cancelaste tu turno de ${turno.servicio} del ${texto(turno.inicio, zona)}.`);
      setAccion(null);
      recargar();
    });

  const confirmarMover = (turno: TurnoPropio, horario: Horario) =>
    ejecutar(async (senal) => {
      try {
        const r = await moverTurno(slug, turno.id, horario.inicio, senal);
        if (senal.aborted) return;
        if (r.resultado === "pendiente_de_aprobacion" && r.inicio_propuesto !== null) {
          setAviso(
            `Pedimos mover tu turno de ${turno.servicio} al ${texto(r.inicio_propuesto, zona)}. Tu turno sigue en su horario original (${texto(r.inicio, zona)}) hasta que el negocio responda.`,
          );
        } else {
          setAviso(`Listo: tu turno de ${turno.servicio} ahora es el ${texto(r.inicio, zona)}.`);
        }
        setAccion(null);
        recargar();
      } catch (e) {
        if (!senal.aborted) manejarFallo(falloDeTurno(e, "mover"), turno.id);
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

  const abrir = (turno: TurnoPropio, tipo: "cancelar" | "mover") => {
    if (ocupado) return;
    setAviso(null);
    setErrorDeAccion(null);
    setAccion({ turnoId: turno.id, panel: tipo === "cancelar" ? { tipo: "cancelar" } : { tipo: "mover", elegido: null, version: 0 } });
  };

  return (
    <section className="mis-turnos" aria-labelledby="mis-turnos-titulo">
      <div className="mis-turnos-cabecera">
        <h2 id="mis-turnos-titulo">Mis turnos</h2>
        {lista.tipo === "listo" && (
          <div className="acciones">
            <Link to={`/${slug}/mis-datos`} className="boton boton-secundario">
              Mis datos
            </Link>
            <button type="button" className="boton boton-secundario" disabled={ocupado} onClick={() => void alCerrarSesion()}>
              Cerrar sesión
            </button>
          </div>
        )}
      </div>

      {aviso !== null && (
        <p role="status" className="aviso-resultado">
          {aviso}
        </p>
      )}

      {lista.tipo === "cargando" && (
        <div role="status" className="mis-turnos-cargando">
          <span className="solo-lectores">Cargando tus turnos…</span>
          <div className="esqueleto esqueleto-turno" aria-hidden="true" />
          <div className="esqueleto esqueleto-turno" aria-hidden="true" />
        </div>
      )}

      {lista.tipo === "error" && (
        <>
          <p role="alert" className="mensaje-error">
            {lista.mensaje}
          </p>
          <p className="acciones">
            <button
              type="button"
              className="boton"
              onClick={() => {
                setLista({ tipo: "cargando" });
                recargar();
              }}
            >
              Reintentar
            </button>
          </p>
        </>
      )}

      {lista.tipo === "sin_sesion" && (
        <AccesoConCodigo
          slug={slug}
          introduccion="Para ver tus turnos, ingresá con el email con el que reservaste. Te mandamos un código."
          aviso={avisoDeIngreso}
          onSesion={() => {
            setAvisoDeIngreso(null);
            setLista({ tipo: "cargando" });
            recargar();
          }}
        />
      )}

      {lista.tipo === "listo" && lista.turnos.length === 0 && (
        <div className="mis-turnos-vacio">
          <p>No tenés turnos próximos en {negocio.nombre}.</p>
          <p className="acciones">
            <Link to={`/${slug}`} className="boton">
              Reservar un turno
            </Link>
          </p>
        </div>
      )}

      {lista.tipo === "listo" && lista.turnos.length > 0 && (
        <>
          <ul className="lista-turnos">
            {lista.turnos.map((turno) => {
              const propio = accion?.turnoId === turno.id ? accion : null;
              return (
                <TarjetaDeTurno
                  key={turno.id}
                  slug={slug}
                  turno={turno}
                  zona={zona}
                  panel={propio?.panel ?? null}
                  ocupado={ocupado}
                  mensaje={errorDeAccion?.turnoId === turno.id ? errorDeAccion.mensaje : null}
                  sinSalida={errorDeAccion?.turnoId === turno.id && errorDeAccion.sinSalida}
                  onAbrir={(tipo) => abrir(turno, tipo)}
                  onCerrar={() => {
                    setAccion(null);
                    setErrorDeAccion(null);
                  }}
                  onConfirmarCancelar={() => void confirmarCancelar(turno)}
                  onElegirHorario={(horario) =>
                    setAccion((a) => (a !== null && a.panel.tipo === "mover" ? { ...a, panel: { ...a.panel, elegido: horario } } : a))
                  }
                  onConfirmarMover={() => {
                    if (propio?.panel.tipo === "mover" && propio.panel.elegido !== null) void confirmarMover(turno, propio.panel.elegido);
                  }}
                  onSesionVencida={() => sesionVencida("Tu sesión venció. Pedí un código nuevo para seguir.")}
                  onActualizar={(motivo) => {
                    setAviso(motivo);
                    setAccion(null);
                    recargar();
                  }}
                />
              );
            })}
          </ul>
          <p className="acciones">
            <Link to={`/${slug}`} className="boton boton-secundario">
              Reservar otro turno
            </Link>
          </p>
        </>
      )}
    </section>
  );
}
