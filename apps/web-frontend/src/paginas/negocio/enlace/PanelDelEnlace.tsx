import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ErrorApi } from "../../../api/cliente";
import { cancelarPorEnlace, confirmarAsistencia, moverPorEnlace, verEnlace, type TurnoDelEnlace } from "../../../api/enlace";
import type { Negocio } from "../../../api/negocios";
import { ahoraDelServidor } from "../../../api/relojDelServidor";
import type { Cancelacion } from "../../../api/turnos";
import { instanteDe, zonaValida } from "../../../compartido/horarios/fechas";
import type { Horario } from "../../../compartido/horarios/tipos";
import { motivoDeNoVer, NoSabemos, useVerEnMisTurnos } from "../../../compartido/NoSabemos";
import { Boton } from "../../../compartido/ui/Boton";
import { Hoja } from "../../../compartido/ui/Hoja";
import { cuandoEs, descripcion, resultadoIncierto, textoDemasiadosCambios } from "../../../compartido/turnos";
import { CambioDeQuienAtiende, YaNoAtiende } from "../../../compartido/QuienAtiende";
import { CambioDeHorario } from "./CambioDeHorario";
import { EncabezadoDelEnlace } from "./EncabezadoDelEnlace";
import { CargandoEnlace, NoSePudoCargar, SinSalidaPorElEnlace } from "./Estados";
import { esEnlaceInvalido, hastaCuando, mensajeAlVerElTurno, sinConfirmar, type AccionDelEnlace } from "./mensajes";
import { TalonDelEnlace } from "./TalonDelEnlace";
import "../../../compartido/negocio/negocio.css";
import "../reserva/reserva.css";
import "./enlace.css";

type Vista =
  | { tipo: "cargando" }
  | { tipo: "error"; mensaje: string }
  | { tipo: "invalido" }
  | { tipo: "listo"; turno: TurnoDelEnlace }
  | { tipo: "cancelado"; turno: TurnoDelEnlace; comprobante: Cancelacion };

/** Lo que se pidió y no se sabe si se hizo. */
interface PorVerificar {
  accion: AccionDelEnlace;
  inicio: string | null;
}

const mismoInstante = (a: string | null, b: string | null) => a !== null && b !== null && Date.parse(a) === Date.parse(b);

/**
 * El turno de un enlace privado: verlo, confirmar que se va, cambiar de horario y cancelar. Un solo pedido a la vez. Si
 * la respuesta de un cambio no llega o el servidor falla, se relee el turno y nunca se afirma que no se hizo.
 */
export function PanelDelEnlace({ negocio, token }: { negocio: Negocio; token: string }) {
  const slug = negocio.slug;
  const zona = zonaValida(negocio.zona_horaria);
  const [vista, setVista] = useState<Vista>(token === "" ? { tipo: "invalido" } : { tipo: "cargando" });
  const [intento, setIntento] = useState(0);
  const [hoja, setHoja] = useState<"cancelar" | "cambiar" | null>(null);
  const [ocupado, setOcupado] = useState<AccionDelEnlace | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [porVerificar, setPorVerificar] = useState<PorVerificar | null>(null);
  /** El turno ya no admite cambios (o no admite más cambios de horario), según el servidor. */
  const [bloqueo, setBloqueo] = useState<"todo" | "cambiar" | null>(null);
  const [elegido, setElegido] = useState<Horario | null>(null);
  const [alternativas, setAlternativas] = useState<readonly { inicio: string }[]>([]);
  const [version, setVersion] = useState(0);
  const [foco, setFoco] = useState(0);
  const enCurso = useRef(false);
  const control = useRef<AbortController | null>(null);
  const titulo = useRef<HTMLHeadingElement>(null);
  const verEnMisTurnos = useVerEnMisTurnos(slug);

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    return () => c.abort();
  }, []);

  useEffect(() => {
    if (token === "") return;
    const c = new AbortController();
    verEnlace(slug, token, c.signal).then(
      (turno) => {
        if (!c.signal.aborted) setVista({ tipo: "listo", turno });
      },
      (e: unknown) => {
        if (c.signal.aborted) return;
        setVista(esEnlaceInvalido(e) ? { tipo: "invalido" } : { tipo: "error", mensaje: mensajeAlVerElTurno(e) });
      },
    );
    return () => c.abort();
  }, [slug, token, intento]);

  // Terminado un pedido, el foco va al título de lo que quedó en pantalla.
  useEffect(() => {
    if (foco > 0) titulo.current?.focus();
  }, [foco]);

  const enfocar = () => setFoco((n) => n + 1);

  const cerrarHoja = () => {
    setHoja(null);
    setElegido(null);
    setAlternativas([]);
  };

  /** Un pedido a la vez: el segundo toque llega antes de que el botón se deshabilite y no hace nada. */
  const ejecutar = async (que: AccionDelEnlace, tarea: (senal: AbortSignal) => Promise<void>) => {
    const senal = control.current?.signal;
    if (enCurso.current || senal === undefined) return;
    enCurso.current = true;
    setOcupado(que);
    setAviso(null);
    setError(null);
    try {
      await tarea(senal);
    } finally {
      enCurso.current = false;
      if (!senal.aborted) setOcupado(null);
    }
  };

  const avisoDeCambio = (resultado: { inicio: string; inicio_propuesto: string | null }) =>
    resultado.inicio_propuesto === null
      ? `Listo: tu turno ahora es el ${descripcion(resultado.inicio, zona)}.`
      : `Pedimos mover tu turno al ${descripcion(resultado.inicio_propuesto, zona)}. Tu turno sigue en su horario original (${descripcion(resultado.inicio, zona)}) hasta que el negocio responda.`;

  /**
   * Relee el turno tras un pedido sin respuesta y, si no prueba que se hizo, dice que no se sabe. `aPedido`: la persona tocó
   * "Ver cómo quedó" y se le muestra lo que haya. Devuelve por qué no se pudo ver.
   *
   * Si el enlace dejó de servir después del pedido (cancelar lo revoca), el turno ya no se puede releer por acá: tampoco se
   * sabe, y "Ver cómo quedó" lleva a "Mis turnos". "Este enlace no funciona." queda para el que ya no servía de antes.
   */
  const releer = async ({ accion, inicio }: PorVerificar, senal: AbortSignal, aPedido = false): Promise<string | null> => {
    let turno: TurnoDelEnlace;
    try {
      turno = await verEnlace(slug, token, senal);
    } catch (e) {
      if (senal.aborted) return null;
      cerrarHoja();
      if (esEnlaceInvalido(e) && aPedido) return verEnMisTurnos(senal);
      setPorVerificar({ accion, inicio });
      return esEnlaceInvalido(e) ? null : motivoDeNoVer(e, mensajeAlVerElTurno(e));
    }
    if (senal.aborted) return null;
    cerrarHoja();
    const cambiado = accion === "cambiar" && (mismoInstante(turno.inicio, inicio) || mismoInstante(turno.inicio_propuesto, inicio));
    if (!aPedido && !cambiado && !(accion === "confirmar" && turno.confirmado)) {
      setPorVerificar({ accion, inicio });
      return null;
    }
    setPorVerificar(null);
    setVista({ tipo: "listo", turno });
    if (cambiado) {
      setAviso(avisoDeCambio(turno));
    } else if (accion === "cambiar") {
      setError(`${sinConfirmar(accion)} Por ahora sigue el ${descripcion(turno.inicio, zona)}.`);
    } else if (accion === "cancelar") {
      setError(`${sinConfirmar(accion)} Por ahora sigue agendado. Esperá unos instantes antes de volver a intentar.`);
    } else if (!turno.confirmado) {
      setError(`${sinConfirmar(accion)} Probá de nuevo en unos instantes.`);
    }
    enfocar();
    return null;
  };

  /** Un rechazo que el servidor explicó: nada se hizo. `guardando`: lo rechazado fue guardar el horario nuevo. */
  const rechazado = (e: unknown, turno: TurnoDelEnlace, guardando = false) => {
    const codigo = e instanceof ErrorApi ? e.codigo : "";
    if (esEnlaceInvalido(e)) {
      cerrarHoja();
      setVista({ tipo: "invalido" });
    } else if (e instanceof ErrorApi && codigo === "fuera_de_plazo") {
      cerrarHoja();
      setVista({ tipo: "listo", turno: { ...turno, en_plazo: false, horas_plazo: e.horasPlazo ?? turno.horas_plazo, contacto: e.contacto } });
    } else if (e instanceof ErrorApi && codigo === "horario_ocupado") {
      const ofrecidas = e.ocupado?.alternativas ?? [];
      setAlternativas(ofrecidas);
      setElegido(null);
      setVersion((v) => v + 1);
      setError(ofrecidas.length > 0 ? "Uy, ese horario se acaba de ocupar. Probá con estos:" : "Ese horario se acaba de ocupar. Elegí otro.");
      return;
    } else if (["horario_pasado", "horario_sin_cambios", "anticipacion_insuficiente", "fecha_fuera_de_rango", "inicio_invalido"].includes(codigo)) {
      setElegido(null);
      setVersion((v) => v + 1);
      setError(codigo === "horario_sin_cambios" ? "Elegiste el mismo horario que ya tenés. Elegí otro." : "Ese horario ya no se puede reservar. Elegí otro.");
      return;
    } else if (codigo === "turno_no_modificable") {
      cerrarHoja();
      setBloqueo("todo");
      setError("Este turno ya no se puede modificar: ya estaba cancelado o terminó.");
    } else if (e instanceof ErrorApi && codigo === "demasiados_cambios") {
      cerrarHoja();
      setBloqueo("cambiar");
      setError(textoDemasiadosCambios(e.motivo));
    } else if (codigo === "cambio_ya_pendiente") {
      cerrarHoja();
      setBloqueo("cambiar");
      setError("Este turno ya tiene un cambio de horario esperando la respuesta del negocio.");
    } else if (codigo === "demasiados_intentos") {
      cerrarHoja();
      setError(mensajeAlVerElTurno(e));
    } else {
      setError(guardando ? "No se guardó. Probá de nuevo." : "No pudimos completar la operación. Probá de nuevo en unos instantes.");
      return;
    }
    enfocar();
  };

  const fallo = async (e: unknown, turno: TurnoDelEnlace, pedido: PorVerificar, senal: AbortSignal) => {
    if (resultadoIncierto(e)) await releer(pedido, senal);
    else rechazado(e, turno, pedido.accion === "cambiar");
  };

  const confirmar = (turno: TurnoDelEnlace) =>
    ejecutar("confirmar", async (senal) => {
      // El botón queda deshabilitado mientras se espera: el foco no se cae a la página.
      titulo.current?.focus();
      try {
        const nuevo = await confirmarAsistencia(slug, token, senal);
        if (senal.aborted) return;
        setVista({ tipo: "listo", turno: nuevo });
        enfocar();
      } catch (e) {
        if (!senal.aborted) await fallo(e, turno, { accion: "confirmar", inicio: null }, senal);
      }
    });

  const cancelar = (turno: TurnoDelEnlace) =>
    ejecutar("cancelar", async (senal) => {
      try {
        const comprobante = await cancelarPorEnlace(slug, token, senal);
        if (senal.aborted) return;
        cerrarHoja();
        setVista({ tipo: "cancelado", turno, comprobante });
        enfocar();
      } catch (e) {
        if (!senal.aborted) await fallo(e, turno, { accion: "cancelar", inicio: null }, senal);
      }
    });

  const cambiar = (turno: TurnoDelEnlace, inicio: string) =>
    ejecutar("cambiar", async (senal) => {
      try {
        const movido = await moverPorEnlace(slug, token, inicio, senal);
        if (senal.aborted) return;
        const pedido = movido.resultado === "pendiente_de_aprobacion";
        let nuevo: TurnoDelEnlace = {
          ...turno,
          inicio: movido.inicio,
          fin: movido.fin,
          inicio_propuesto: pedido ? movido.inicio_propuesto : null,
          fin_propuesto: pedido ? movido.fin_propuesto : null,
          confirmado: pedido && turno.confirmado,
        };
        // El plazo y el contacto dependen del horario nuevo; si no se pueden releer, queda lo que dijo el cambio.
        try {
          nuevo = await verEnlace(slug, token, senal);
        } catch {
          if (senal.aborted) return;
        }
        if (senal.aborted) return;
        cerrarHoja();
        setVista({ tipo: "listo", turno: nuevo });
        setAviso(avisoDeCambio(nuevo));
        enfocar();
      } catch (e) {
        if (!senal.aborted) await fallo(e, turno, { accion: "cambiar", inicio }, senal);
      }
    });

  const turnoVigente = vista.tipo === "listo" ? vista.turno : null;
  const turnoActual = useRef(turnoVigente);
  const alRechazar = useRef(rechazado);
  useEffect(() => {
    turnoActual.current = turnoVigente;
    alRechazar.current = rechazado;
  });
  const falloAlPedirHorarios = useCallback((e: ErrorApi) => {
    if (turnoActual.current !== null) alRechazar.current(e, turnoActual.current);
  }, []);

  const otroTurno = (
    <Link to={`/${slug}`} className="reserva-principal ui-enlace-suelto">
      Sacar otro turno
    </Link>
  );

  const listo = vista.tipo === "listo" ? vista.turno : null;
  const inicio = listo === null ? null : instanteDe(listo.inicio);
  const limite = listo === null || inicio === null ? null : new Date(inicio.getTime() - listo.horas_plazo * 3_600_000);
  const porAprobar = listo?.estado === "pending";
  const cambioPendiente = listo !== null && listo.inicio_propuesto !== null;
  const editable = bloqueo !== "todo";
  const puedeCambiar = editable && bloqueo === null && !cambioPendiente;

  return (
    <div className="pagina-negocio">
      <EncabezadoDelEnlace negocio={negocio} />

      {vista.tipo === "cargando" && <CargandoEnlace texto="Cargando tu turno…" />}

      {vista.tipo === "error" && (
        <NoSePudoCargar
          mensaje={vista.mensaje}
          onReintentar={() => {
            setVista({ tipo: "cargando" });
            setIntento((n) => n + 1);
          }}
        />
      )}

      {vista.tipo === "invalido" && (
        <SinSalidaPorElEnlace titulo="Este enlace no funciona." refTitulo={titulo}>
          <Link to={`/${slug}/mis-turnos`} className="reserva-principal ui-enlace-suelto">
            Ver mis turnos
          </Link>
        </SinSalidaPorElEnlace>
      )}

      {vista.tipo === "cancelado" && (
        <section className="reserva-paso">
          <TalonDelEnlace
            codigo={vista.comprobante.codigo}
            inicio={vista.comprobante.inicio}
            fin={vista.comprobante.fin}
            zona={zona}
            servicio={vista.turno.servicio}
            profesional={vista.turno.profesional}
            sello="CANCELADO"
          />
          <h2 ref={titulo} tabIndex={-1} className="reserva-titulo">
            Cancelaste tu turno.
          </h2>
          {otroTurno}
        </section>
      )}

      {listo !== null && porVerificar !== null && (
        <section className="reserva-paso">
          <NoSabemos que={porVerificar.accion === "cancelar" ? "baja" : "cambio"} estilo="reserva" onVer={(senal) => releer(porVerificar, senal, true)} />
        </section>
      )}

      {listo !== null && porVerificar === null && (
          <section className="reserva-paso">
            <TalonDelEnlace
              codigo={listo.codigo}
              inicio={listo.inicio}
              fin={listo.fin}
              zona={zona}
              servicio={listo.servicio}
              profesional={listo.profesional}
              sello={porAprobar ? "EN ESPERA" : listo.confirmado ? "CONFIRMADO" : "AGENDADO"}
            />
            <CambioDeQuienAtiende antes={listo.atendia_antes} ahora={listo.profesional} />
            <h2 ref={titulo} tabIndex={-1} className="reserva-titulo" data-foco-de-respaldo>
              {!listo.en_plazo ? "Ya no se puede cambiar online." : porAprobar ? "Falta el OK del local." : listo.confirmado ? "Genial. Te esperamos." : "¿Venís?"}
            </h2>
            {porAprobar && listo.confirmado && <p className="reserva-texto">Anotamos que venís.</p>}
            {cambioPendiente && listo.inicio_propuesto !== null && (
              <p className="reserva-texto">
                Pediste moverlo al {descripcion(listo.inicio_propuesto, zona)}. Tu turno sigue en su horario hasta que el negocio responda.
              </p>
            )}
            {aviso !== null && (
              <p role="status" className="aviso-resultado">
                {aviso}
              </p>
            )}
            {error !== null && hoja === null && (
              <p role="alert" className="mensaje-error">
                {error}
              </p>
            )}
            {!listo.en_plazo ? (
              <p className="reserva-texto">Para cambios, escribile al local.</p>
            ) : (
              editable && limite !== null && <p className="reserva-texto">Podés cambiarlo o cancelarlo hasta {hastaCuando(limite, ahoraDelServidor(), zona)}.</p>
            )}

            {editable && !listo.confirmado && (
              <button type="button" className="reserva-principal" disabled={ocupado !== null} onClick={() => void confirmar(listo)}>
                {ocupado === "confirmar" ? "Confirmando…" : "Confirmo"}
              </button>
            )}
            {editable && listo.en_plazo && (
              <p className="reserva-enlaces">
                {puedeCambiar && (
                  <button
                    type="button"
                    className="reserva-enlace"
                    disabled={ocupado !== null}
                    onClick={() => {
                      setError(null);
                      setAviso(null);
                      setHoja("cambiar");
                    }}
                  >
                    Cambiar
                  </button>
                )}
                <button
                  type="button"
                  className="reserva-enlace"
                  disabled={ocupado !== null}
                  onClick={() => {
                    setError(null);
                    setAviso(null);
                    setHoja("cancelar");
                  }}
                >
                  Cancelar
                </button>
              </p>
            )}
            {/* El contacto es texto libre del negocio: se muestra, no se arma un enlace con él. */}
            {listo.contacto !== null && listo.contacto.trim() !== "" && (
              <div className="enlace-contacto">
                <p className="enlace-contacto-rotulo">Contacto del local</p>
                <p className="reserva-texto">{listo.contacto}</p>
              </div>
            )}
            {bloqueo === "todo" && otroTurno}

            {hoja === "cancelar" && (
              <Hoja titulo="¿Cancelar tu turno?" textoCerrar="Volver" bloqueada={ocupado !== null} alCerrar={() => {
                setError(null);
                cerrarHoja();
              }}>
                <p>{cuandoEs(listo.inicio, zona)}</p>
                {error !== null && (
                  <p role="alert" className="mensaje-error">
                    {error}
                  </p>
                )}
                <Boton disabled={ocupado !== null} onClick={() => void cancelar(listo)}>
                  {ocupado === "cancelar" ? "Cancelando…" : "Sí, cancelar"}
                </Boton>
              </Hoja>
            )}
            {hoja === "cambiar" && (
              <Hoja titulo="Cambiar" bloqueada={ocupado !== null} alCerrar={() => {
                setError(null);
                cerrarHoja();
              }}>
                {!listo.profesional_atiende ? (
                  <YaNoAtiende nombre={listo.profesional} />
                ) : (
                  <>
                  <p>
                    {listo.servicio} con {listo.profesional}
                  </p>
                  {error !== null && (
                    <p role="alert" className="mensaje-error">
                      {error}
                    </p>
                  )}
                  {alternativas.length > 0 && (
                    <div className="enlace-alternativas">
                      {alternativas.map((a) => (
                        <button key={a.inicio} type="button" className="ui-chip" disabled={ocupado !== null} onClick={() => void cambiar(listo, a.inicio)}>
                          {descripcion(a.inicio, zona)}
                        </button>
                      ))}
                    </div>
                  )}
                  <CambioDeHorario
                    key={version}
                    slug={slug}
                    token={token}
                    zona={zona}
                    elegido={elegido}
                    ocupado={ocupado !== null}
                    onElegir={setElegido}
                    onGuardar={(nuevoInicio) => void cambiar(listo, nuevoInicio)}
                    onFalloDelTurno={falloAlPedirHorarios}
                  />
                  </>
                )}
              </Hoja>
            )}
          </section>
      )}
    </div>
  );
}
