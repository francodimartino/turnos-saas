import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ErrorApi, type HorarioOcupado } from "../../../api/cliente";
import type { MisDatos } from "../../../api/datos";
import type { Negocio } from "../../../api/negocios";
import { ahoraDelServidor } from "../../../api/relojDelServidor";
import { reservar, type Reserva } from "../../../api/reservas";
import { cerrarSesion, consultarSesion } from "../../../api/sesion";
import { normalizarEmail } from "../../../compartido/acceso/codigo";
import { useAccesoPorCodigo } from "../../../compartido/acceso/useAccesoPorCodigo";
import type { ResultadoDeEnvio } from "../../../compartido/acceso/WidgetTurnstile";
import { instanteDe } from "../../../compartido/horarios/fechas";
import type { Horario } from "../../../compartido/horarios/tipos";
import { mensajeAlCerrarSesion } from "../../../compartido/mensajesDeError";
import { NoSabemos, useVerEnMisTurnos } from "../../../compartido/NoSabemos";
import { Talon } from "./talon/Talon";
import { VERSION_POLITICA } from "../../../politica";
import { CodigoDeReserva } from "./CodigoDeReserva";
import { normalizarNombre, validarDatos, type CampoDelFormulario, type DatosDelFormulario, type ErroresDelFormulario } from "./datos";
import { DatosConVerificacion } from "./DatosConVerificacion";
import { FormularioDeDatos } from "./FormularioDeDatos";
import { HojaDeOcupado } from "./HojaDeOcupado";
import { huellaDelPedido, type AlmacenDeIntento } from "./intento";
import { falloAlReservar, textoDelPedido, type FalloAlReservar } from "./mensajes";
import { normalizarTelefono } from "../../../compartido/telefono";
import { DetalleDelTurno, momentoDe, type Servicio } from "./turno";
import { sesionConLoEscrito, useSesionDelNegocio } from "./useSesionDelNegocio";
import { useDuenoDeLoEscrito, type LoEscrito } from "./useLoEscrito";
import { useUnoALaVez } from "./useUnoALaVez";

/** Lo que el servidor confirmó, con lo necesario para el talón final. */
export interface ReservaHecha {
  reserva: Reserva;
  /** El email enmascarado de la sesión, si se pudo saber. */
  email: string | null;
  /** Nombre de pila, si se sabe. */
  nombre: string | null;
}

interface Props {
  slug: string;
  negocio: Negocio;
  servicio: Servicio;
  horario: Horario;
  /** Profesionales entre los que se está eligiendo (todos con "cualquiera"). */
  candidatos: readonly string[];
  zona: string;
  /** Lo escrito y de quién es; lo guarda quien monta este componente. */
  persona: LoEscrito;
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
  const { slug, negocio, servicio, horario, candidatos, zona, persona, nivel, intento } = props;
  const { datos, setDatos: onDatos, emailApartado } = persona;
  const { sesion, setSesion, recargar } = useSesionDelNegocio(slug);
  const [ficha, setFicha] = useState<"datos" | "consentimiento" | null>(null);
  const [falla, setFalla] = useState<FalloAlReservar | null>(null);
  const [errores, setErrores] = useState<ErroresDelFormulario>({});
  const [mensaje, setMensaje] = useState<string | null>(null);
  const { enviando, ejecutar } = useUnoALaVez();
  const titulo = useRef<HTMLHeadingElement>(null);
  const verEnMisTurnos = useVerEnMisTurnos(slug);
  const [enfocar, setEnfocar] = useState<{ campo: CampoDelFormulario } | null>(null);
  // El horario que se ocupó, a quién se le pidió (`null`: "cualquiera") y lo que el servidor ofrece en su lugar.
  const [ocupado, setOcupado] = useState<{ inicio: string; pedido: string | null; respuesta: HorarioOcupado | null } | null>(null);
  // El acceso por código (pedir el código y canjearlo) es el mismo de otras pantallas; al abrir la sesión sigue con la reserva.
  const reservarAlTenerSesion = useRef<(senal: AbortSignal) => Promise<void>>(async () => {});
  const acceso = useAccesoPorCodigo({ slug, onSesion: (senal) => reservarAlTenerSesion.current(senal) });
  useDuenoDeLoEscrito(persona, sesion);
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
    persona.olvidar();
    acceso.pedirOtro();
    limpiar();
    setFicha(null);
    setSesion({ autenticada: false });
  };

  /** `persona` es la que se tocó en la hoja; sin ella va el profesional elegido o, con "cualquiera", ninguno y lo asigna el servidor. */
  const hacerReserva = async (senal: AbortSignal, elegido: Horario = horario, conQuien?: string, escritos: DatosDelFormulario = datos) => {
    limpiar();
    // Con el código recién canjeado ya hay sesión: si algo falla, la pantalla pasa a la de confirmar.
    const quedarConfirmando = () => {
      setSesion((s) => sesionConLoEscrito(s, escritos));
      acceso.pedirOtro();
    };
    const instante = instanteDe(elegido.inicio);
    if (instante === null || instante.getTime() <= ahoraDelServidor().getTime()) {
      quedarConfirmando();
      setFalla({ tipo: "vencido", mensaje: "Ese horario ya pasó. Elegí otro." });
      return;
    }
    const nombre = normalizarNombre(escritos.nombre);
    const telefono = normalizarTelefono(escritos.telefono);
    const pedido = conQuien ?? (candidatos.length === 1 ? candidatos[0]! : null);
    // Un reintento tras un corte repite la misma clave y el mismo cuerpo; otro pedido lleva otra clave.
    const enviado = intento.completar({ servicioId: servicio.id, inicio: elegido.inicio, profesional: pedido, nombre, telefono, aceptaPolitica: escritos.aceptaPolitica });
    const clave = intento.para(huellaDelPedido(enviado));
    try {
      const reserva = await reservar(
        slug,
        {
          servicio_id: servicio.id,
          profesional_id: pedido,
          inicio: elegido.inicio,
          nombre: enviado.nombre,
          telefono: enviado.telefono,
          acepta_politica: enviado.aceptaPolitica,
          version_politica: enviado.aceptaPolitica ? VERSION_POLITICA : null,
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
      if (fallo.tipo === "incierto") intento.quedoSinRespuesta(enviado);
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
    reservarAlTenerSesion.current = (senal) => {
      // Recién con el código confirmado vuelve lo que había quedado apartado.
      const escritos = persona.recuperar() ?? datos;
      persona.ingreso(normalizarEmail(escritos.email));
      return hacerReserva(senal, horario, undefined, escritos);
    };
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
  // Antes de pintar: el formulario que tenía el foco ya no está.
  useLayoutEffect(() => {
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
    if (emailApartado !== null && email !== emailApartado) {
      persona.esOtro(email);
      setMensaje("Para seguir, completá tus datos.");
      return "sin_enviar";
    }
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
            onClick={recargar}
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
            {falla !== null && <Falla falla={falla} onElegirOtro={props.onElegirOtro} />}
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
        {emailApartado !== null && (
          <p role="status" className="reserva-texto">
            Tu sesión venció. Ingresá tu email para seguir.
          </p>
        )}
        <DatosConVerificacion
          soloEmail={emailApartado !== null}
          datos={datos}
          onDatos={onDatos}
          errores={errores}
          mensaje={mensaje}
          enviando={trabajando}
          enfocar={enfocar}
          textoBoton="Mandame el código"
          textoEnviando="Mandando…"
          onErrores={conErrores}
          onEnviar={alPedirCodigo}
        />
        {volver}
      </>
    );
  })();

  if (falla?.tipo === "incierto") {
    return (
      <section className="reserva-paso flujo-reserva">
        <NoSabemos que="turno" estilo="reserva" onVer={verEnMisTurnos} />
      </section>
    );
  }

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

/** "¿Lo confirmamos?": quien ya ingresó ve sus datos y confirma sin código. */
function Confirmacion({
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
  const repetir = falla?.tipo === "reintentar" || falla?.tipo === "nueva_clave";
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
      {falla !== null && <Falla falla={falla} onElegirOtro={onElegirOtro} />}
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

function Falla({ falla, onElegirOtro }: { falla: FalloAlReservar; onElegirOtro: (motivo: string) => void }) {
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
      {falla.tipo === "politica" && (
        <button type="button" className="reserva-principal" onClick={() => window.location.reload()}>
          Recargar la página
        </button>
      )}
    </>
  );
}
