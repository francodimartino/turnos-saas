import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ErrorApi, type HorarioOcupado } from "../../../api/cliente";
import { verMisDatos, type MisDatos } from "../../../api/datos";
import type { Negocio } from "../../../api/negocios";
import { ahoraDelServidor } from "../../../api/relojDelServidor";
import { reservar, type Reserva } from "../../../api/reservas";
import { cerrarSesion, consultarSesion } from "../../../api/sesion";
import { normalizarEmail } from "../../../compartido/acceso/codigo";
import { useAccesoPorCodigo } from "../../../compartido/acceso/useAccesoPorCodigo";
import { useTurnstile, type ResultadoDeEnvio } from "../../../compartido/acceso/WidgetTurnstile";
import { instanteDe } from "../../../compartido/horarios/fechas";
import type { Horario } from "../../../compartido/horarios/tipos";
import { mensajeAlCerrarSesion } from "../../../compartido/mensajesDeError";
import { Talon } from "./talon/Talon";
import { VERSION_POLITICA } from "../../../politica";
import { CodigoDeReserva } from "./CodigoDeReserva";
import { DATOS_VACIOS, normalizarNombre, validarDatos, type CampoDelFormulario, type DatosDelFormulario, type ErroresDelFormulario } from "./datos";
import { FormularioDeDatos } from "./FormularioDeDatos";
import { HojaDeOcupado } from "./HojaDeOcupado";
import { huellaDelPedido, type AlmacenDeIntento } from "./intento";
import { FALLA_DE_VERIFICACION, FALTA_LA_VERIFICACION, falloAlReservar, textoDelPedido, type FalloAlReservar } from "./mensajes";
import { normalizarTelefono } from "../../../compartido/telefono";
import { DetalleDelTurno, momentoDe, type Servicio } from "./turno";

/** Lo que el servidor confirmó, con lo necesario para el talón final. */
export interface ReservaHecha {
  reserva: Reserva;
  /** El email enmascarado de la sesión, si se pudo saber. */
  email: string | null;
  /** Nombre de pila, si se sabe. */
  nombre: string | null;
}

type Sesion = null | "error" | { autenticada: false } | { autenticada: true; email: string | null; datos: MisDatos | null };

interface Props {
  slug: string;
  negocio: Negocio;
  servicio: Servicio;
  horario: Horario;
  /** Profesionales entre los que se está eligiendo (todos con "cualquiera"). */
  candidatos: readonly string[];
  zona: string;
  datos: DatosDelFormulario;
  onDatos: (datos: DatosDelFormulario) => void;
  /** Paso 2 (datos o confirmación) o 3 (código); lo dice el historial del navegador. */
  nivel: 2 | 3;
  /** El código salió: paso 3. */
  onCodigoEnviado: () => void;
  /** Un paso atrás. */
  onVolver: () => void;
  /** Vuelve a la frase sin horario (se ocupó o venció), con el motivo. */
  onElegirOtro: (motivo: string) => void;
  /** Vuelve a la frase con todos los horarios abiertos. */
  onVerTodos: () => void;
  /** Cambia el horario elegido sin salir del paso (una de las alternativas). */
  onCambiarHorario: (horario: Horario) => void;
  /**
   * Intento de reserva en curso (clave de idempotencia): lo guarda quien monta este componente para que sobreviva a volver
   * a la frase y elegir el mismo horario tras un corte, sin perder la clave.
   */
  intento: AlmacenDeIntento;
  onReservado: (hecha: ReservaHecha) => void;
}

const ORDEN_DE_CAMPOS: CampoDelFormulario[] = ["nombre", "telefono", "email", "aceptaPolitica"];

const nombreDePila = (nombre: string | null | undefined) => nombre?.trim().split(/\s+/)[0] || null;

/**
 * Pasos 2 y 3 de la reserva. Con sesión en el negocio solo se confirma; sin ella, datos y aceptación de la política,
 * verificación anti-robots, código por email y reserva. Lo escrito vive solo en memoria (lo guarda quien monta este
 * componente) y la sesión es una cookie `HttpOnly` que nunca se lee acá.
 */
export function FlujoDeReserva(props: Props) {
  const { slug, negocio, servicio, horario, candidatos, zona, datos, onDatos, nivel, intento } = props;
  const [sesion, setSesion] = useState<Sesion>(null);
  const [ficha, setFicha] = useState<"datos" | "consentimiento" | null>(null);
  const [falla, setFalla] = useState<FalloAlReservar | null>(null);
  const [errores, setErrores] = useState<ErroresDelFormulario>({});
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [enfocar, setEnfocar] = useState<{ campo: CampoDelFormulario } | null>(null);
  const [intentoDeSesion, setIntentoDeSesion] = useState(0);
  // El horario que se ocupó, a quién se le pidió (`null`: "cualquiera") y lo que el servidor ofrece en su lugar.
  const [ocupado, setOcupado] = useState<{ inicio: string; pedido: string | null; respuesta: HorarioOcupado | null } | null>(null);
  // El acceso por código (pedir el código y canjearlo) es el mismo de otras pantallas; al abrir la sesión sigue con la reserva.
  const reservarAlTenerSesion = useRef<(senal: AbortSignal) => Promise<void>>(async () => {});
  const acceso = useAccesoPorCodigo({ slug, onSesion: (senal) => reservarAlTenerSesion.current(senal) });
  const enCurso = useRef(false);
  const control = useRef<AbortController | null>(null);
  const titulo = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    return () => c.abort();
  }, []);

  // ¿Ya hay sesión en este negocio? Si la hay se saltea el código y se muestran los datos de la ficha, si el servidor
  // los da (pide un código verificado hace poco).
  useEffect(() => {
    const c = new AbortController();
    (async () => {
      try {
        const actual = await consultarSesion(slug, c.signal);
        if (!actual.autenticada) {
          if (!c.signal.aborted) setSesion({ autenticada: false });
          return;
        }
        const propios = await verMisDatos(slug, c.signal).catch(() => null);
        if (!c.signal.aborted) setSesion({ autenticada: true, email: actual.emailEnmascarado, datos: propios });
      } catch {
        if (!c.signal.aborted) setSesion("error");
      }
    })();
    return () => c.abort();
  }, [slug, intentoDeSesion]);

  /** Un solo pedido a la vez: el segundo toque llega antes de que el botón se deshabilite y no hace nada. */
  const ejecutar = async (tarea: (senal: AbortSignal) => Promise<void>) => {
    const senal = control.current?.signal;
    if (enCurso.current || senal === undefined) return;
    enCurso.current = true;
    setEnviando(true);
    try {
      await tarea(senal);
    } finally {
      enCurso.current = false;
      if (!senal.aborted) setEnviando(false);
    }
  };

  const conErrores = (campos: ErroresDelFormulario, texto: string | null = null) => {
    setErrores(campos);
    setMensaje(texto);
    const primero = ORDEN_DE_CAMPOS.find((c) => campos[c] !== undefined);
    if (primero !== undefined) setEnfocar({ campo: primero });
  };
  const limpiar = () => {
    setErrores({});
    setMensaje(null);
    setFalla(null);
  };

  /** "No soy …": cierra la sesión y empieza de cero (datos, intento y su clave). Si el cierre falla, sigue en la misma pantalla con el aviso. */
  const noSoy = async (senal: AbortSignal) => {
    try {
      await cerrarSesion(slug, senal);
    } catch (e) {
      if (!senal.aborted) setMensaje(mensajeAlCerrarSesion(e));
      return;
    }
    if (senal.aborted) return;
    intento.olvidar();
    onDatos(DATOS_VACIOS);
    acceso.pedirOtro();
    limpiar();
    setFicha(null);
    setSesion({ autenticada: false });
  };

  /** `persona` es la que se tocó en la hoja; sin ella va el profesional elegido o, con "cualquiera", ninguno y lo asigna el servidor. */
  const hacerReserva = async (senal: AbortSignal, elegido: Horario = horario, persona?: string) => {
    limpiar();
    // Con el código recién canjeado ya hay sesión: si algo falla, la pantalla pasa a la de confirmar.
    const quedarConfirmando = () => {
      setSesion((s) =>
        s !== null && s !== "error" && s.autenticada
          ? s
          : {
              autenticada: true,
              email: normalizarEmail(datos.email),
              datos: { nombre: normalizarNombre(datos.nombre), telefono: datos.telefono.trim() || null, email: normalizarEmail(datos.email), canales: [], politica: null, lista_espera: [] },
            },
      );
      acceso.pedirOtro();
    };
    const instante = instanteDe(elegido.inicio);
    if (instante === null || instante.getTime() <= ahoraDelServidor().getTime()) {
      quedarConfirmando();
      setFalla({ tipo: "vencido", mensaje: "Ese horario ya pasó. Elegí otro." });
      return;
    }
    const nombre = normalizarNombre(datos.nombre);
    const telefono = normalizarTelefono(datos.telefono);
    const pedido = persona ?? (candidatos.length === 1 ? candidatos[0]! : null);
    // Un reintento tras un corte repite la misma clave y el mismo cuerpo; otro pedido lleva otra clave.
    const clave = intento.para(
      huellaDelPedido({ servicioId: servicio.id, inicio: elegido.inicio, profesional: pedido, nombre, telefono, aceptaPolitica: datos.aceptaPolitica }),
    );
    try {
      const reserva = await reservar(
        slug,
        {
          servicio_id: servicio.id,
          profesional_id: pedido,
          inicio: elegido.inicio,
          nombre,
          telefono,
          acepta_politica: datos.aceptaPolitica,
          version_politica: datos.aceptaPolitica ? VERSION_POLITICA : null,
        },
        clave,
        senal,
      );
      intento.olvidar();
      // La reserva no devuelve el email: se pregunta a la sesión (que lo da enmascarado). Si falla, el resultado sale sin el aviso.
      const email = await consultarSesion(slug, senal).then(
        (s) => s.emailEnmascarado,
        () => null,
      );
      const conocido = sesion !== null && sesion !== "error" && sesion.autenticada ? sesion.datos?.nombre : null;
      if (!senal.aborted) props.onReservado({ reserva, email, nombre: nombreDePila(conocido ?? nombre) });
    } catch (e) {
      if (senal.aborted) return;
      const fallo = falloAlReservar(e);
      // Ese intento ya no sirve: el próximo pedido empieza con una clave nueva.
      if (fallo.tipo === "nueva_clave") intento.olvidar();
      if (fallo.tipo === "sesion") {
        // La sesión venció: sigue el camino normal (datos y código), sin mensaje de error.
        acceso.pedirOtro();
        setFicha(null);
        setSesion({ autenticada: false });
        return;
      }
      quedarConfirmando();
      if (fallo.tipo === "datos") {
        if (fallo.campo === "aceptaPolitica") {
          setFicha((f) => f ?? "consentimiento");
          conErrores({ aceptaPolitica: "Para seguir, aceptá la política de privacidad." });
        } else {
          setFicha("datos");
          conErrores(fallo.campo === null ? {} : { [fallo.campo]: fallo.mensaje }, fallo.mensaje);
        }
        return;
      }
      setFalla(fallo);
      if (fallo.tipo === "ocupado") setOcupado({ inicio: elegido.inicio, pedido, respuesta: e instanceof ErrorApi ? e.ocupado : null });
    }
  };

  useEffect(() => {
    reservarAlTenerSesion.current = (senal) => hacerReserva(senal);
  });
  const trabajando = enviando || acceso.enviando;

  const conSesion = sesion !== null && sesion !== "error" && sesion.autenticada ? sesion : null;
  const enCodigo = conSesion === null && nivel === 3 && acceso.fase.tipo === "codigo";
  const pantalla =
    sesion === null ? "comprobando" : sesion === "error" ? "error" : conSesion !== null ? (ficha === "datos" ? "ficha" : "confirmar") : enCodigo ? "codigo" : "datos";
  const TITULOS: Record<typeof pantalla, string> = {
    comprobando: "¿Lo confirmamos?",
    error: "¿Lo confirmamos?",
    confirmar: "¿Lo confirmamos?",
    ficha: "¿A nombre de quién?",
    datos: "¿A nombre de quién?",
    codigo: "Revisá tu email",
  };

  // El paso 3 del historial es solo el del código: si la pantalla pasa a otra cosa (sesión vencida, "No soy …", una reserva
  // que falló) se vuelve al 2, para que Volver y Atrás siempre cambien de pantalla.
  const volviendo = useRef(false);
  const sobraElPaso = nivel === 3 && !trabajando && !enCodigo;
  const { onVolver } = props;
  useEffect(() => {
    if (nivel !== 3) volviendo.current = false;
    else if (sobraElPaso && !volviendo.current) {
      volviendo.current = true;
      onVolver();
    }
  }, [nivel, sobraElPaso, onVolver]);

  // Cada pantalla nueva lleva el foco a su título: el lector de pantalla anuncia dónde está. Salvo que a la vez se abra
  // la hoja (el foco es de la hoja) o se haya pedido enfocar un campo con error.
  const previo = useRef<{ pantalla: string | null; enfocar: typeof enfocar }>({ pantalla: null, enfocar });
  const hayHoja = ocupado !== null;
  useEffect(() => {
    const antes = previo.current;
    previo.current = { pantalla, enfocar };
    if (antes.pantalla !== pantalla && antes.enfocar === enfocar && !hayHoja) titulo.current?.focus();
  }, [pantalla, enfocar, hayHoja]);

  // La hoja de horario ocupado no la abre un control: al cerrarla el foco va al título.
  const cerrarHoja = () => {
    setOcupado(null);
    titulo.current?.focus();
  };

  const alPedirCodigo = async (token: string | null): Promise<ResultadoDeEnvio> => {
    const email = normalizarEmail(datos.email) ?? "";
    setErrores({});
    setMensaje(null);
    const fallo = await acceso.pedir(email, token);
    if (fallo === null) {
      props.onCodigoEnviado();
      return "enviado";
    }
    conErrores(fallo.campoEmail ? { email: fallo.mensaje } : {}, fallo.campoEmail ? null : textoDelPedido(fallo));
    return "rechazado";
  };

  const alConfirmarFicha = () => {
    const encontrados = validarDatos(datos, { email: false });
    if (ficha === "consentimiento") {
      delete encontrados.nombre;
      delete encontrados.telefono;
    }
    if (Object.keys(encontrados).length > 0) {
      conErrores(encontrados);
      return;
    }
    void ejecutar((senal) => hacerReserva(senal));
  };

  const nombresDelHorario = negocio.profesionales.filter((p) => horario.profesionales.includes(p.id)).map((p) => p.nombre);
  const momento = momentoDe(horario.inicio, zona);

  const volver = (
    <button type="button" className="reserva-enlace" disabled={trabajando} onClick={props.onVolver}>
      Volver
    </button>
  );

  const cuerpo = (() => {
    if (sesion === null) {
      return (
        <p role="status" className="reserva-texto">
          Revisando si ya ingresaste…
        </p>
      );
    }
    if (sesion === "error") {
      return (
        <>
          <p role="alert" className="mensaje-error">
            No pudimos revisar tu sesión. Revisá tu conexión e intentá de nuevo.
          </p>
          <button
            type="button"
            className="reserva-principal"
            onClick={() => {
              setSesion(null);
              setIntentoDeSesion((n) => n + 1);
            }}
          >
            Reintentar
          </button>
          {volver}
        </>
      );
    }
    if (conSesion !== null) {
      if (ficha === "datos") {
        return (
          <>
            {falla !== null && <Falla slug={slug} falla={falla} onElegirOtro={props.onElegirOtro} />}
            <FormularioDeDatos
              datos={datos}
              onDatos={onDatos}
              errores={errores}
              conEmail={false}
              mensaje={mensaje}
              enviando={trabajando}
              textoBoton="Confirmar turno"
              textoEnviando="Confirmando…"
              enfocar={enfocar}
              onEnviar={alConfirmarFicha}
            />
            {volver}
          </>
        );
      }
      return (
        <Confirmacion
          slug={slug}
          sesion={conSesion}
          falla={falla}
          mensaje={mensaje}
          trabajando={trabajando}
          onConfirmar={() => void ejecutar((senal) => hacerReserva(senal))}
          onElegirOtro={props.onElegirOtro}
          onNoSoy={() => void ejecutar(noSoy)}
          volver={volver}
          consentimiento={
            ficha === "consentimiento"
              ? (boton) => (
                  <FormularioDeDatos
                    datos={datos}
                    onDatos={onDatos}
                    errores={errores}
                    conDatos={false}
                    conEmail={false}
                    mensaje={null}
                    enviando={trabajando}
                    textoBoton={boton}
                    textoEnviando="Confirmando…"
                    enfocar={enfocar}
                    onEnviar={alConfirmarFicha}
                  />
                )
              : null
          }
        />
      );
    }
    if (enCodigo && acceso.fase.tipo === "codigo") {
      const { email, vigenciaMin } = acceso.fase;
      return (
        <CodigoDeReserva
          email={email}
          vigenciaMin={vigenciaMin}
          mensaje={acceso.mensaje}
          enviando={trabajando}
          onConfirmar={acceso.confirmar}
          onReenviar={(token) => acceso.pedir(email, token)}
          onCambiarEmail={props.onVolver}
        />
      );
    }
    return (
      <>
        <DatosConVerificacion
          datos={datos}
          onDatos={onDatos}
          errores={errores}
          mensaje={mensaje}
          enviando={trabajando}
          enfocar={enfocar}
          onErrores={conErrores}
          onEnviar={alPedirCodigo}
        />
        {volver}
      </>
    );
  })();

  return (
    <section className="reserva-paso flujo-reserva" aria-labelledby="flujo-titulo">
      <Talon
        tamano="chico"
        hora={momento?.hora}
        fecha={momento?.fecha}
        detalle={<DetalleDelTurno servicio={servicio} profesional={nombresDelHorario.length === 1 ? nombresDelHorario[0]! : "cualquiera"} />}
      />
      <h2 id="flujo-titulo" className="reserva-titulo" ref={titulo} tabIndex={-1}>
        {TITULOS[pantalla]}
      </h2>
      {cuerpo}
      {ocupado !== null && (
        <HojaDeOcupado
          equipo={negocio.profesionales}
          ocupado={ocupado.inicio}
          pedido={ocupado.pedido}
          respuesta={ocupado.respuesta}
          zona={zona}
          onCerrar={cerrarHoja}
          onVerTodos={props.onVerTodos}
          onElegir={(nuevo) => {
            cerrarHoja();
            props.onCambiarHorario(nuevo);
            void ejecutar((senal) => hacerReserva(senal, nuevo, nuevo.profesionales[0]));
          }}
        />
      )}
    </section>
  );
}

/** Paso 2 sin sesión: el formulario con la verificación anti-robots, que vive solo mientras está en pantalla. */
function DatosConVerificacion({
  datos,
  onDatos,
  errores,
  mensaje,
  enviando,
  enfocar,
  onErrores,
  onEnviar,
}: {
  datos: DatosDelFormulario;
  onDatos: (d: DatosDelFormulario) => void;
  errores: ErroresDelFormulario;
  mensaje: string | null;
  enviando: boolean;
  enfocar: { campo: CampoDelFormulario } | null;
  onErrores: (errores: ErroresDelFormulario, texto?: string | null) => void;
  onEnviar: (token: string | null) => Promise<ResultadoDeEnvio>;
}) {
  const turnstile = useTurnstile("pedir_codigo", FALLA_DE_VERIFICACION);
  const [falta, setFalta] = useState(false);
  const enviar = async () => {
    const encontrados = validarDatos(datos, { email: true });
    if (Object.keys(encontrados).length > 0) {
      setFalta(false);
      onErrores(encontrados);
      return;
    }
    if (turnstile.activo && turnstile.token === null) {
      onErrores({});
      setFalta(true);
      return;
    }
    setFalta(false);
    // El token se gasta al llegar al servidor: solo un intento rechazado pide uno nuevo.
    turnstile.tras(await onEnviar(turnstile.token));
  };
  return (
    <FormularioDeDatos
      datos={datos}
      onDatos={onDatos}
      errores={errores}
      conEmail
      mensaje={mensaje}
      enviando={enviando}
      textoBoton="Mandame el código"
      textoEnviando="Mandando…"
      extra={
        turnstile.widget !== null && (
          <div className="verificacion">
            {turnstile.widget}
            {falta && turnstile.token === null && (
              <p role="alert" className="campo-error">
                {FALTA_LA_VERIFICACION}
              </p>
            )}
          </div>
        )
      }
      enfocar={enfocar}
      onEnviar={() => void enviar()}
    />
  );
}

/** "¿Lo confirmamos?": quien ya ingresó ve sus datos y confirma sin código. */
function Confirmacion({
  slug,
  sesion,
  falla,
  mensaje,
  trabajando,
  onConfirmar,
  onElegirOtro,
  onNoSoy,
  volver,
  consentimiento,
}: {
  slug: string;
  sesion: { email: string | null; datos: MisDatos | null };
  falla: FalloAlReservar | null;
  mensaje: string | null;
  trabajando: boolean;
  onConfirmar: () => void;
  onElegirOtro: (motivo: string) => void;
  onNoSoy: () => void;
  volver: ReactNode;
  /** Solo si el servidor pide aceptar la política: la casilla con su botón. */
  consentimiento: ((textoDelBoton: string) => ReactNode) | null;
}) {
  const { datos } = sesion;
  const email = datos?.email ?? sesion.email;
  const pila = nombreDePila(datos?.nombre);
  const repetir = falla?.tipo === "reintentar" || falla?.tipo === "incierto" || falla?.tipo === "nueva_clave";
  const texto = falla?.tipo === "nueva_clave" ? "Reservar de nuevo" : repetir ? "Reintentar" : "Confirmar turno";
  const puedeConfirmar = falla === null || repetir;
  return (
    <>
      <div className="reserva-tarjeta">
        {datos?.nombre && (
          <p>
            <strong>{datos.nombre}</strong>
          </p>
        )}
        {datos?.telefono && <p>{datos.telefono}</p>}
        {email ? <p className="email-destino">{email}</p> : !datos && <p>Ya ingresaste en este dispositivo.</p>}
      </div>
      {mensaje !== null && (
        <p role="alert" className="mensaje-error">
          {mensaje}
        </p>
      )}
      {falla !== null && <Falla slug={slug} falla={falla} onElegirOtro={onElegirOtro} />}
      {puedeConfirmar &&
        (consentimiento !== null ? (
          consentimiento(texto)
        ) : (
          <button type="button" className="reserva-principal" disabled={trabajando} onClick={onConfirmar}>
            {trabajando ? "Confirmando…" : texto}
          </button>
        ))}
      <button type="button" className="reserva-enlace" disabled={trabajando} onClick={onNoSoy}>
        {pila === null ? "No soy yo" : `No soy ${pila}`}
      </button>
      {volver}
    </>
  );
}

function Falla({ slug, falla, onElegirOtro }: { slug: string; falla: FalloAlReservar; onElegirOtro: (motivo: string) => void }) {
  return (
    <>
      <p role="alert" className="mensaje-error">
        {falla.mensaje}
      </p>
      {(falla.tipo === "ocupado" || falla.tipo === "vencido") && (
        <button type="button" className="reserva-principal" onClick={() => onElegirOtro(falla.mensaje)}>
          Elegir otro horario
        </button>
      )}
      {falla.tipo === "incierto" && (
        <Link to={`/${slug}/mis-turnos`} className="reserva-enlace ui-enlace-suelto">
          Ver mis turnos
        </Link>
      )}
      {falla.tipo === "politica" && (
        <button type="button" className="reserva-principal" onClick={() => window.location.reload()}>
          Recargar la página
        </button>
      )}
    </>
  );
}
