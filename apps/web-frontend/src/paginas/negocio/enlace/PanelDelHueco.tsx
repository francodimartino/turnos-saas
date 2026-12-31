import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { Link } from "react-router-dom";
import { ErrorApi } from "../../../api/cliente";
import { verMisDatos, type MisDatos } from "../../../api/datos";
import { tomarHueco, verHueco, type HuecoOfrecido } from "../../../api/enlace";
import type { Negocio } from "../../../api/negocios";
import type { Reserva } from "../../../api/reservas";
import { cerrarSesion, consultarSesion } from "../../../api/sesion";
import { verMisTurnos } from "../../../api/turnos";
import { AccesoConCodigo } from "../../../compartido/acceso/AccesoConCodigo";
import { fechaEnZona, fechaLarga, horaEnZona, instanteDe, zonaValida } from "../../../compartido/horarios/fechas";
import { mensajeAlCerrarSesion } from "../../../compartido/mensajesDeError";
import { NoSabemos, useVerEnMisTurnos } from "../../../compartido/NoSabemos";
import { normalizarTelefono } from "../../../compartido/telefono";
import { resultadoIncierto } from "../../../compartido/turnos";
import { useTituloAjustado } from "../../../compartido/ui/useTituloAjustado";
import { VERSION_POLITICA } from "../../../politica";
import { CodigoDeReserva } from "../reserva/CodigoDeReserva";
import { DATOS_VACIOS, normalizarNombre, validarDatos, type CampoDelFormulario, type DatosDelFormulario, type ErroresDelFormulario } from "../reserva/datos";
import { FormularioDeDatos } from "../reserva/FormularioDeDatos";
import { avisoDeEmail, falloAlReservar } from "../reserva/mensajes";
import { EncabezadoDelEnlace } from "./EncabezadoDelEnlace";
import { CargandoEnlace, NoSePudoCargar, SinSalidaPorElEnlace } from "./Estados";
import { esHuecoNoDisponible, mensajeAlVerElTurno } from "./mensajes";
import { TalonDelEnlace } from "./TalonDelEnlace";
import "../../../compartido/negocio/negocio.css";
import "../reserva/reserva.css";
import "./enlace.css";

type Vista =
  | { tipo: "cargando" }
  | { tipo: "error"; mensaje: string }
  | { tipo: "invalido"; nota: string | null }
  | { tipo: "ofrecido"; hueco: HuecoOfrecido }
  | { tipo: "ocupado" }
  | { tipo: "vencido" }
  | { tipo: "sin_saber" }
  | { tipo: "tomado"; reserva: Reserva; codigo: string | undefined; email: string | null; nombre: string | null };

type Sesion = null | "error" | { autenticada: false } | { autenticada: true; email: string | null; datos: MisDatos | null };

/** Qué pasa con el botón después de un rechazo que deja la pantalla como estaba. */
type Falla = { mensaje: string; tipo: "reintentar" | "sin_boton" | "politica" | "otro_email" | "no_cerro" };

const nombreDePila = (nombre: string | null | undefined) => nombre?.trim().split(/\s+/)[0] || null;

/** Con qué empieza la pantalla después de un cambio de persona: el horario ofrecido (no es de nadie) y el aviso. */
interface Entrada {
  vuelta: number;
  hueco: HuecoOfrecido;
  aviso: string | null;
}

interface PropsDeUnaPersona {
  negocio: Negocio;
  token: string;
  /** `null` la primera vez. Si no, ya se sabe que no hay sesión: se muestra el ingreso sin volver a pedir nada. */
  entrada: Entrada | null;
  onCambioDePersona: (hueco: HuecoOfrecido, aviso: string | null) => void;
}

/**
 * El horario que ofrece un aviso de hueco: verlo, ingresar con el código por email y tomarlo. Lo toma quien confirma
 * primero. Un solo pedido a la vez; si la respuesta de la confirmación no llega o el servidor falla, se buscan los turnos
 * propios y nunca se afirma que no se tomó.
 *
 * Cada vez que la persona puede cambiar (la sesión vence o se cierra) la pantalla se vuelve a montar desde cero: datos,
 * errores, mensajes, formularios y pedidos en vuelo de antes desaparecen.
 */
export function PanelDelHueco({ negocio, token }: { negocio: Negocio; token: string }) {
  const [entrada, setEntrada] = useState<Entrada | null>(null);
  const cambiar = useCallback((hueco: HuecoOfrecido, aviso: string | null) => setEntrada((e) => ({ hueco, aviso, vuelta: (e?.vuelta ?? 0) + 1 })), []);
  return <HuecoParaUnaPersona key={entrada?.vuelta ?? 0} negocio={negocio} token={token} entrada={entrada} onCambioDePersona={cambiar} />;
}

function HuecoParaUnaPersona({ negocio, token, entrada, onCambioDePersona }: PropsDeUnaPersona) {
  const slug = negocio.slug;
  const zona = zonaValida(negocio.zona_horaria);
  const [vista, setVista] = useState<Vista>(
    entrada !== null ? { tipo: "ofrecido", hueco: entrada.hueco } : token === "" ? { tipo: "invalido", nota: null } : { tipo: "cargando" },
  );
  const [sesion, setSesion] = useState<Sesion>(entrada === null ? null : { autenticada: false });
  const [intento, setIntento] = useState(0);
  const [intentoDeSesion, setIntentoDeSesion] = useState(0);
  const [ocupado, setOcupado] = useState(false);
  /** Lo que está en curso es el cierre de la sesión, no la confirmación. */
  const [saliendo, setSaliendo] = useState(false);
  const [falla, setFalla] = useState<Falla | null>(null);
  const [avisoDeAcceso, setAvisoDeAcceso] = useState<string | null>(entrada?.aviso ?? null);
  /** El servidor pide completar la ficha o aceptar la política antes de dar el turno. */
  const [ficha, setFicha] = useState<"datos" | "consentimiento" | null>(null);
  const [datos, setDatos] = useState<DatosDelFormulario>(DATOS_VACIOS);
  const [errores, setErrores] = useState<ErroresDelFormulario>({});
  const [enfocarCampo, setEnfocarCampo] = useState<{ campo: CampoDelFormulario } | null>(null);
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

  const sinPedir = entrada !== null;
  useEffect(() => {
    if (token === "" || sinPedir) return;
    const c = new AbortController();
    verHueco(slug, token, c.signal).then(
      (hueco) => {
        if (!c.signal.aborted) setVista({ tipo: "ofrecido", hueco });
      },
      (e: unknown) => {
        if (c.signal.aborted) return;
        setVista(esHuecoNoDisponible(e) ? { tipo: "invalido", nota: null } : { tipo: "error", mensaje: mensajeAlVerElTurno(e, "este horario") });
      },
    );
    return () => c.abort();
  }, [slug, token, intento, sinPedir]);

  useEffect(() => {
    if (token === "" || sinPedir) return;
    const c = new AbortController();
    (async () => {
      try {
        const actual = await consultarSesion(slug, c.signal);
        if (!actual.autenticada) {
          if (!c.signal.aborted) setSesion({ autenticada: false });
          return;
        }
        // La ficha solo se puede ver con un código verificado hace poco: sin ella se muestra el email.
        const propios = await verMisDatos(slug, c.signal).catch(() => null);
        if (!c.signal.aborted) setSesion({ autenticada: true, email: actual.emailEnmascarado, datos: propios });
      } catch {
        if (!c.signal.aborted) setSesion("error");
      }
    })();
    return () => c.abort();
  }, [slug, token, intentoDeSesion, sinPedir]);

  // Tras un cambio de persona el foco va al título: lo que lo tenía ya no existe.
  useEffect(() => {
    if (sinPedir) titulo.current?.focus();
  }, [sinPedir]);

  // Terminado un pedido, el foco va al título de lo que quedó en pantalla.
  useEffect(() => {
    if (foco > 0) titulo.current?.focus();
  }, [foco]);

  const enfocar = () => setFoco((n) => n + 1);

  /** Un pedido a la vez: el segundo toque llega antes de que el botón se deshabilite y no hace nada. */
  const ejecutar = async (tarea: (senal: AbortSignal) => Promise<void>) => {
    const senal = control.current?.signal;
    if (enCurso.current || senal === undefined) return;
    enCurso.current = true;
    setOcupado(true);
    setFalla(null);
    setErrores({});
    // El botón queda deshabilitado mientras se espera: el foco no se cae a la página.
    titulo.current?.focus();
    try {
      await tarea(senal);
    } finally {
      enCurso.current = false;
      if (!senal.aborted) setOcupado(false);
    }
  };

  /** El turno de la persona en este mismo horario, si figura: así se sabe si un pedido sin respuesta lo tomó. */
  const buscarPropio = async (hueco: HuecoOfrecido, senal: AbortSignal) => {
    try {
      const { turnos } = await verMisTurnos(slug, senal);
      return (
        turnos.find((t) => Date.parse(t.inicio) === Date.parse(hueco.inicio) && t.servicio === hueco.servicio && t.profesional === hueco.profesional) ?? null
      );
    } catch (e) {
      return e instanceof ErrorApi && e.estado === 401 ? ("sin_sesion" as const) : null;
    }
  };

  const tomado = async (reserva: Reserva, codigo: string | undefined, conocido: string | null, senal: AbortSignal) => {
    // La reserva no devuelve el email: se pregunta a la sesión, que lo da enmascarado.
    const email = await consultarSesion(slug, senal).then(
      (s) => s.emailEnmascarado,
      () => null,
    );
    if (senal.aborted) return;
    setVista({ tipo: "tomado", reserva, codigo, email, nombre: nombreDePila(conocido) });
    enfocar();
  };

  const tomar = async (hueco: HuecoOfrecido, conocido: string | null, senal: AbortSignal) => {
    const nombre = normalizarNombre(datos.nombre);
    try {
      const reserva = await tomarHueco(
        slug,
        {
          token,
          nombre,
          telefono: normalizarTelefono(datos.telefono),
          acepta_politica: datos.aceptaPolitica,
          version_politica: datos.aceptaPolitica ? VERSION_POLITICA : null,
        },
        senal,
      );
      if (!senal.aborted) await tomado(reserva, undefined, conocido ?? nombre, senal);
    } catch (e) {
      if (!senal.aborted) await rechazado(e, hueco, conocido, senal);
    }
  };

  const rechazado = async (e: unknown, hueco: HuecoOfrecido, conocido: string | null, senal: AbortSignal) => {
    const codigo = e instanceof ErrorApi ? e.codigo : "";
    const incierto = resultadoIncierto(e);
    if (incierto || codigo === "horario_ocupado") {
      // También ante "ocupado": quien lo ocupó pudo ser un intento propio cuya respuesta no llegó.
      const propio = await buscarPropio(hueco, senal);
      if (senal.aborted) return;
      if (propio !== null && propio !== "sin_sesion") {
        const reserva = { id: propio.id, estado: propio.estado, servicio: propio.servicio, profesional: propio.profesional, inicio: propio.inicio, fin: propio.fin, vence_en: null };
        await tomado(reserva, propio.codigo, conocido, senal);
        return;
      }
      // Sin sesión no se puede saber; "Ver cómo quedó" lleva a ingresar en "Mis turnos", sin volver a confirmar solo.
      if (incierto || propio === "sin_sesion") {
        setVista({ tipo: "sin_saber" });
        return;
      }
      setVista({ tipo: "ocupado" });
    } else if (esHuecoNoDisponible(e)) {
      setVista({ tipo: "invalido", nota: "El enlace venció o se dio de baja antes de confirmar: con este intento no se tomó el turno." });
    } else if (codigo === "hueco_de_otro_email") {
      setFalla({ tipo: "otro_email", mensaje: "Ingresá con el mismo email con el que te anotaste en la lista de espera." });
    } else if (codigo === "demasiados_intentos") {
      setFalla({ tipo: "reintentar", mensaje: mensajeAlVerElTurno(e) });
    } else {
      const fallo = falloAlReservar(e);
      if (fallo.tipo === "sesion") {
        onCambioDePersona(hueco, fallo.mensaje);
      } else if (fallo.tipo === "datos") {
        if (fallo.campo === "aceptaPolitica") {
          setFicha((f) => f ?? "consentimiento");
          setErrores({ aceptaPolitica: "Para seguir, aceptá la política de privacidad." });
          setEnfocarCampo({ campo: "aceptaPolitica" });
          return;
        }
        setFicha("datos");
        if (fallo.campo !== null) {
          setErrores({ [fallo.campo]: fallo.mensaje });
          setEnfocarCampo({ campo: fallo.campo });
          return;
        }
        setFalla({ tipo: "reintentar", mensaje: fallo.mensaje });
      } else if (fallo.tipo === "vencido") {
        setVista({ tipo: "vencido" });
      } else if (fallo.tipo === "politica") {
        setFalla({ tipo: "politica", mensaje: fallo.mensaje });
      } else if (fallo.tipo === "informar") {
        setFalla({ tipo: "sin_boton", mensaje: fallo.mensaje });
      } else {
        setFalla({ tipo: "reintentar", mensaje: "No pudimos confirmar tu reserva. Probá de nuevo en unos instantes." });
      }
    }
    enfocar();
  };

  const alConfirmar = (hueco: HuecoOfrecido, conocido: string | null) => {
    if (ficha !== null) {
      const encontrados = validarDatos(datos, { email: false });
      if (ficha === "consentimiento") {
        delete encontrados.nombre;
        delete encontrados.telefono;
      }
      const primero = (["nombre", "telefono", "aceptaPolitica"] as const).find((c) => encontrados[c] !== undefined);
      if (primero !== undefined) {
        setErrores(encontrados);
        setEnfocarCampo({ campo: primero });
        return;
      }
    }
    void ejecutar((senal) => tomar(hueco, conocido, senal));
  };

  /** Cierra la sesión para ingresar con otro email. */
  const salir = (hueco: HuecoOfrecido) => {
    const deOtroEmail = falla?.tipo === "otro_email";
    return ejecutar(async (senal) => {
      setSaliendo(true);
      try {
        await cerrarSesion(slug, senal);
      } catch (e) {
        if (!senal.aborted) {
          setSaliendo(false);
          setFalla({ tipo: deOtroEmail ? "otro_email" : "no_cerro", mensaje: mensajeAlCerrarSesion(e) });
        }
        return;
      }
      if (!senal.aborted) onCambioDePersona(hueco, null);
    });
  };

  const misTurnos = (clase: string) => (
    <Link to={`/${slug}/mis-turnos`} className={`${clase} ui-enlace-suelto`}>
      Ver mis turnos
    </Link>
  );
  const otroHorario = (
    <Link to={`/${slug}`} className="reserva-principal ui-enlace-suelto">
      Elegir otro horario
    </Link>
  );

  const ofrecido = vista.tipo === "ofrecido" ? vista.hueco : null;
  const conSesion = sesion !== null && sesion !== "error" && sesion.autenticada ? sesion : null;

  return (
    <div className="pagina-negocio">
      <EncabezadoDelEnlace negocio={negocio} />

      {(vista.tipo === "cargando" || (ofrecido !== null && sesion === null)) && <CargandoEnlace texto="Cargando el horario…" />}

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
          {vista.nota === null ? (
            <p className="reserva-texto">Puede que haya vencido o que ya se haya usado.</p>
          ) : (
            <p role="alert" className="mensaje-error">
              {vista.nota}
            </p>
          )}
          {otroHorario}
          {misTurnos("reserva-enlace")}
        </SinSalidaPorElEnlace>
      )}

      {vista.tipo === "ocupado" && (
        <SinSalidaPorElEnlace titulo="Ese horario ya no está libre." refTitulo={titulo}>
          <p className="reserva-texto">Si ya lo habías confirmado, lo ves en Mis turnos.</p>
          {otroHorario}
          {misTurnos("reserva-enlace")}
        </SinSalidaPorElEnlace>
      )}

      {vista.tipo === "vencido" && (
        <SinSalidaPorElEnlace titulo="Ese horario ya no se puede reservar." refTitulo={titulo}>
          {otroHorario}
          {misTurnos("reserva-enlace")}
        </SinSalidaPorElEnlace>
      )}

      {vista.tipo === "sin_saber" && (
        <section className="reserva-paso">
          <NoSabemos que="turno" estilo="reserva" onVer={verEnMisTurnos} />
        </section>
      )}

      {vista.tipo === "tomado" && <Tomado negocio={negocio} zona={zona} vista={vista} refTitulo={titulo} />}

      {ofrecido !== null && sesion !== null && (
        <section className="reserva-paso flujo-reserva">
          <TalonDelEnlace
            inicio={ofrecido.inicio}
            fin={ofrecido.fin}
            zona={zona}
            servicio={ofrecido.servicio}
            profesional={ofrecido.profesional}
            rotulo="Hueco libre"
            etiqueta="El horario que se liberó"
          />
          <h2 ref={titulo} tabIndex={-1} className="reserva-titulo">
            ¿Lo querés?
          </h2>
          <p className="reserva-texto">Es para el primero que lo pida.</p>

          {sesion === "error" ? (
            <>
              <p role="alert" className="mensaje-error">
                No pudimos revisar tu sesión. Revisá tu conexión e intentá de nuevo.
              </p>
              <button
                type="button"
                className="reserva-principal"
                onClick={() => {
                  titulo.current?.focus();
                  setSesion(null);
                  setIntentoDeSesion((n) => n + 1);
                }}
              >
                Reintentar
              </button>
            </>
          ) : conSesion === null ? (
            <AccesoConCodigo
              slug={slug}
              introduccion="Ingresá con el mismo email con el que te anotaste en la lista de espera."
              aviso={avisoDeAcceso}
              claseBoton="reserva-principal"
              onSesion={(email) => {
                setAvisoDeAcceso(null);
                setFalla(null);
                setSesion({ autenticada: true, email, datos: null });
                enfocar();
                // Como al reservar: el código confirma el turno.
                return ejecutar((senal) => tomar(ofrecido, null, senal));
              }}
              pasoDeCodigo={(acceso, email, vigenciaMin) => (
                <CodigoDeReserva
                  email={email}
                  vigenciaMin={vigenciaMin}
                  mensaje={acceso.mensaje}
                  enviando={acceso.enviando}
                  onConfirmar={acceso.confirmar}
                  onReenviar={(t) => acceso.pedir(email, t)}
                  onCambiarEmail={acceso.pedirOtro}
                />
              )}
            />
          ) : (
            <>
              {(conSesion.datos !== null || conSesion.email !== null) && (
                <div className="reserva-tarjeta">
                  {conSesion.datos?.nombre && (
                    <p>
                      <strong>{conSesion.datos.nombre}</strong>
                    </p>
                  )}
                  {conSesion.datos?.telefono && <p>{conSesion.datos.telefono}</p>}
                  <p className="email-destino">{conSesion.datos?.email ?? conSesion.email}</p>
                </div>
              )}
              {falla !== null && (
                <p role="alert" className="mensaje-error">
                  {falla.mensaje}
                </p>
              )}
              {falla?.tipo === "politica" && (
                <button type="button" className="reserva-principal" onClick={() => window.location.reload()}>
                  Recargar la página
                </button>
              )}
              {falla?.tipo === "otro_email" && (
                <button type="button" className="reserva-principal" disabled={ocupado} onClick={() => void salir(ofrecido)}>
                  Ingresar con otro email
                </button>
              )}
              {(falla === null || falla.tipo === "reintentar" || falla.tipo === "no_cerro") &&
                (ficha !== null ? (
                  <FormularioDeDatos
                    datos={datos}
                    onDatos={setDatos}
                    errores={errores}
                    conDatos={ficha === "datos"}
                    conEmail={false}
                    mensaje={null}
                    enviando={ocupado}
                    textoBoton="Confirmar turno"
                    textoEnviando={saliendo ? "Confirmar turno" : "Confirmando…"}
                    enfocar={enfocarCampo}
                    onEnviar={() => alConfirmar(ofrecido, conSesion.datos?.nombre ?? null)}
                  />
                ) : (
                  <button type="button" className="reserva-principal" disabled={ocupado} onClick={() => alConfirmar(ofrecido, conSesion.datos?.nombre ?? null)}>
                    {ocupado && !saliendo ? "Confirmando…" : falla === null || falla.tipo === "no_cerro" ? "Confirmar turno" : "Reintentar"}
                  </button>
                ))}
              {falla?.tipo === "sin_boton" && misTurnos("reserva-enlace")}
              {falla?.tipo !== "otro_email" && (
                <button type="button" className="reserva-enlace" disabled={ocupado} onClick={() => void salir(ofrecido)}>
                  {nombreDePila(conSesion.datos?.nombre) === null ? "No soy yo" : `No soy ${nombreDePila(conSesion.datos?.nombre)}`}
                </button>
              )}
            </>
          )}
        </section>
      )}
    </div>
  );
}

/** El turno ya es de la persona: el mismo cierre que al reservar. No ofrece volver a confirmar. */
function Tomado({
  negocio,
  zona,
  vista,
  refTitulo,
}: {
  negocio: Negocio;
  zona: string;
  vista: Extract<Vista, { tipo: "tomado" }>;
  refTitulo: RefObject<HTMLHeadingElement | null>;
}) {
  useTituloAjustado(refTitulo);
  const { reserva } = vista;
  const pendiente = reserva.estado === "pending";
  const vence = reserva.vence_en === null ? null : instanteDe(reserva.vence_en);
  return (
    <section className="reserva-paso flujo-reserva">
      <TalonDelEnlace
        codigo={vista.codigo}
        inicio={reserva.inicio}
        fin={reserva.fin}
        zona={zona}
        servicio={reserva.servicio}
        profesional={reserva.profesional}
        sello={pendiente ? "EN ESPERA" : "AGENDADO"}
      />
      <h2 ref={refTitulo} tabIndex={-1} className="reserva-titulo">
        {pendiente ? "Falta el OK del local." : vista.nombre === null ? "Listo." : `Listo, ${vista.nombre}.`}
      </h2>
      {pendiente ? (
        <p role="status" className="reserva-texto">
          {vence === null
            ? `${negocio.nombre} tiene que confirmarlo.`
            : `${negocio.nombre} tiene hasta el ${fechaLarga(fechaEnZona(vence, zona))} a las ${horaEnZona(vence, zona)}.`}{" "}
          Te avisamos por email.
        </p>
      ) : (
        <p role="status" className="reserva-texto">
          {avisoDeEmail(reserva.estado, vista.email) ?? "Tu turno está confirmado."}
        </p>
      )}
      <Link to={`/${negocio.slug}/mis-turnos`} className="reserva-principal ui-enlace-suelto">
        {pendiente ? "Ver mis turnos" : "Cambiar algo"}
      </Link>
    </section>
  );
}
