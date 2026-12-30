import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ErrorApi } from "../../../api/cliente";
import { reservar, type Reserva } from "../../../api/reservas";
import { ahoraDelServidor } from "../../../api/relojDelServidor";
import { cerrarSesion, consultarSesion } from "../../../api/sesion";
import { mensajeAlCerrarSesion } from "../../../compartido/mensajesDeError";
import { PasoCodigo } from "../../../compartido/acceso/PasoCodigo";
import { useAccesoPorCodigo } from "../../../compartido/acceso/useAccesoPorCodigo";
import { useTurnstile, type ResultadoDeEnvio } from "../../../compartido/acceso/WidgetTurnstile";
import type { Negocio } from "../../../api/negocios";
import { VERSION_POLITICA } from "../../../politica";
import { describirInstante, fechaEnZona, fechaLarga, horaEnZona, instanteDe } from "../../../compartido/horarios/fechas";
import type { Horario } from "../../../compartido/horarios/tipos";
import { Boton } from "../../../compartido/ui/Boton";
import { Tarjeta } from "../../../compartido/ui/Tarjeta";
import { PasoDeReserva, Tilde } from "../PasoDeReserva";
import { ResumenDelTurno } from "../ResumenDelTurno";
import { PasosElegidos } from "./PasosElegidos";
import { normalizarEmail } from "../../../compartido/acceso/codigo";
import {
  normalizarNombre,
  validarDatos,
  type CampoDelFormulario,
  DATOS_VACIOS,
  type DatosDelFormulario,
  type ErroresDelFormulario,
} from "./datos";
import { FormularioDeDatos } from "./FormularioDeDatos";
import { avisoDeEmail, falloAlReservar, type FalloAlReservar } from "./mensajes";
import { huellaDelPedido, type AlmacenDeIntento } from "./intento";
import { normalizarTelefono } from "./telefono";
import "./reserva.css";

type Servicio = Negocio["servicios"][number];

type Paso =
  | { tipo: "comprobando" }
  | { tipo: "error_sesion" }
  /** Sin sesión: nombre, teléfono, email y aceptación, con la verificación anti-bots. */
  | { tipo: "datos" }
  /** Con sesión: solo falta confirmar. `email` es el enmascarado que mandó el servidor (null si no vino). */
  | { tipo: "confirmar"; email: string | null }
  /** Con sesión, pero la ficha necesita nombre, teléfono o la aceptación de la política. */
  | { tipo: "datos_ficha" }
  | { tipo: "reservando" }
  | { tipo: "falla"; falla: FalloAlReservar }
  | { tipo: "listo"; reserva: Reserva; email: string | null };

interface Props {
  slug: string;
  negocio: Negocio;
  servicio: Servicio;
  horario: Horario;
  zona: string;
  datos: DatosDelFormulario;
  onDatos: (datos: DatosDelFormulario) => void;
  /** Vuelve a la elección del día y la hora conservando el horario elegido. */
  onCambiarHorario: () => void;
  /** Vuelve a la elección sin horario (se ocupó o venció), con el motivo. */
  onElegirOtro: (motivo: string) => void;
  /**
   * Intento de reserva en curso (clave de idempotencia): lo guarda quien monta este componente para que sobreviva a
   * "Cambiar el horario" y volver al mismo horario tras un corte, sin perder la clave.
   */
  intento: AlmacenDeIntento;
  /** Termina (reserva hecha): empieza de nuevo. */
  onTerminar: () => void;
}

const TITULOS: Record<Paso["tipo"], string> = {
  comprobando: "Confirmá tu reserva",
  error_sesion: "Confirmá tu reserva",
  datos: "Tus datos",
  confirmar: "Confirmá tu reserva",
  datos_ficha: "Tus datos",
  reservando: "Confirmando tu reserva",
  falla: "No pudimos reservar",
  listo: "Reserva hecha",
};

const ORDEN_DE_CAMPOS: CampoDelFormulario[] = ["nombre", "telefono", "email", "aceptaPolitica"];

/**
 * Reserva del horario elegido: si ya hay sesión en el negocio solo se confirma; si no, datos y aceptación de la política
 * -> verificación anti-bots -> código por email -> reserva. Lo escrito vive solo en memoria (lo guarda quien monta este
 * componente) y la sesión es una cookie `HttpOnly` que nunca se lee acá.
 */
export function FlujoDeReserva({ slug, negocio, servicio, horario, zona, datos, onDatos, onCambiarHorario, onElegirOtro, intento, onTerminar }: Props) {
  const [paso, setPaso] = useState<Paso>({ tipo: "comprobando" });
  const [errores, setErrores] = useState<ErroresDelFormulario>({});
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [enfocar, setEnfocar] = useState<{ campo: CampoDelFormulario } | null>(null);
  const [intentoDeSesion, setIntentoDeSesion] = useState(0);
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

  // ¿Ya hay sesión en este negocio? Si la hay se saltea el código.
  useEffect(() => {
    const c = new AbortController();
    consultarSesion(slug, c.signal).then(
      (sesion) => {
        if (!c.signal.aborted) setPaso(sesion.autenticada ? { tipo: "confirmar", email: sesion.emailEnmascarado } : { tipo: "datos" });
      },
      () => {
        if (!c.signal.aborted) setPaso({ tipo: "error_sesion" });
      },
    );
    return () => c.abort();
  }, [slug, intentoDeSesion]);

  const ir = useCallback((siguiente: Paso, texto: string | null = null) => {
    setErrores({});
    setMensaje(texto);
    setPaso(siguiente);
  }, []);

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

  /** "No soy yo": cierra la sesión y empieza de cero (datos, intento y su clave). Si el cierre falla, sigue en la misma pantalla con el aviso. */
  const noSoyYo = async (senal: AbortSignal) => {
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
    ir({ tipo: "datos" });
  };

  const hacerReserva = async (senal: AbortSignal) => {
    const instante = instanteDe(horario.inicio);
    if (instante === null || instante.getTime() <= ahoraDelServidor().getTime()) {
      ir({ tipo: "falla", falla: { tipo: "vencido", mensaje: "Ese horario ya pasó. Elegí otro." } });
      return;
    }
    ir({ tipo: "reservando" });
    const nombre = normalizarNombre(datos.nombre);
    const telefono = normalizarTelefono(datos.telefono);
    // Con "cualquiera" hay varios profesionales con ese horario: si el primero se ocupó recién, se prueba con el siguiente.
    const candidatos = horario.profesionales;
    // Un reintento tras un corte repite la misma clave y el mismo profesional; otro pedido lleva otra clave.
    let actual = intento.para(
      huellaDelPedido({ servicioId: servicio.id, inicio: horario.inicio, profesionales: candidatos, nombre, telefono, aceptaPolitica: datos.aceptaPolitica }),
    );
    try {
      for (let i = actual.indice; i < candidatos.length; i++) {
        try {
          const reserva = await reservar(
            slug,
            {
              servicio_id: servicio.id,
              profesional_id: candidatos[i] ?? "",
              inicio: horario.inicio,
              nombre,
              telefono,
              acepta_politica: datos.aceptaPolitica,
              version_politica: datos.aceptaPolitica ? VERSION_POLITICA : null,
            },
            actual.clave,
            senal,
          );
          intento.olvidar();
          // La reserva no devuelve el email: se pregunta a la sesión (que lo da enmascarado). Si falla, el resultado sale sin el aviso.
          const email = await consultarSesion(slug, senal).then(
            (s) => s.emailEnmascarado,
            () => null,
          );
          if (!senal.aborted) ir({ tipo: "listo", reserva, email });
          return;
        } catch (e) {
          if (e instanceof ErrorApi && e.codigo === "horario_ocupado" && i < candidatos.length - 1) {
            actual = intento.avanzar() ?? actual;
            continue;
          }
          throw e;
        }
      }
    } catch (e) {
      if (senal.aborted) return;
      const falla = falloAlReservar(e);
      // Ese intento ya no sirve: el próximo pedido empieza con una clave nueva.
      if (falla.tipo === "nueva_clave") intento.olvidar();
      if (falla.tipo === "sesion") {
        acceso.pedirOtro();
        ir({ tipo: "datos" }, falla.mensaje);
      }
      else if (falla.tipo === "datos") {
        ir({ tipo: "datos_ficha" });
        conErrores(falla.campo === null ? {} : { [falla.campo]: falla.mensaje }, falla.mensaje);
      } else ir({ tipo: "falla", falla });
    }
  };

  useEffect(() => {
    reservarAlTenerSesion.current = hacerReserva;
  });
  const ocupado = enviando || acceso.enviando;
  const claveDeFoco = paso.tipo === "datos" ? `datos-${acceso.fase.tipo}` : paso.tipo;

  // Cada paso lleva el foco a su título: el lector de pantalla anuncia dónde está.
  useEffect(() => {
    titulo.current?.focus();
  }, [claveDeFoco]);

  const alPedirCodigo = async (token: string | null): Promise<ResultadoDeEnvio> => {
    const encontrados = validarDatos(datos, { email: true });
    if (Object.keys(encontrados).length > 0) {
      conErrores(encontrados);
      return "sin_enviar";
    }
    setErrores({});
    setMensaje(null);
    const fallo = await acceso.pedir(normalizarEmail(datos.email) ?? "", token);
    if (fallo === null) return "enviado";
    conErrores(fallo.campoEmail ? { email: fallo.mensaje } : {}, fallo.campoEmail ? null : fallo.mensaje);
    return "rechazado";
  };

  const alConfirmarFicha = () => {
    const encontrados = validarDatos(datos, { email: false });
    if (Object.keys(encontrados).length > 0) {
      conErrores(encontrados);
      return;
    }
    void ejecutar(hacerReserva);
  };

  const cambiar = (
    <Boton variante="secundario" className="boton-de-texto" disabled={ocupado} onClick={onCambiarHorario}>
      Cambiar el horario
    </Boton>
  );

  const cuerpo = (() => {
    switch (paso.tipo) {
      case "comprobando":
        return (
          <p role="status" className="cargando">
            Revisando si ya ingresaste…
          </p>
        );
      case "error_sesion":
        return (
          <>
            <p role="alert" className="mensaje-error">
              No pudimos revisar tu sesión. Revisá tu conexión e intentá de nuevo.
            </p>
            <p className="acciones">
              <Boton onClick={() => setIntentoDeSesion((n) => n + 1)}>Reintentar</Boton>
              {cambiar}
            </p>
          </>
        );
      case "datos":
        if (acceso.fase.tipo === "codigo") {
          return (
            <>
              <PasoCodigo
                email={acceso.fase.email}
                vigenciaMin={acceso.fase.vigenciaMin}
                mensaje={acceso.mensaje}
                enviando={ocupado}
                textoConfirmar="Confirmar y reservar"
                onConfirmar={(codigo) => void acceso.confirmar(codigo)}
                onPedirOtro={() => {
                  acceso.pedirOtro();
                  ir({ tipo: "datos" });
                }}
              />
              <p className="acciones">{cambiar}</p>
            </>
          );
        }
        return (
          <DatosConVerificacion
            datos={datos}
            onDatos={onDatos}
            errores={errores}
            mensaje={mensaje}
            enviando={ocupado}
            enfocar={enfocar}
            onEnviar={alPedirCodigo}
            cambiar={cambiar}
          />
        );
      case "confirmar":
        return (
          <>
            {paso.email === null ? (
              <p className="quien-reserva">Ya ingresaste en este dispositivo</p>
            ) : (
              <p className="quien-reserva">
                Vas a reservar como <strong>{paso.email}</strong>
              </p>
            )}
            {mensaje !== null && (
              <p role="alert" className="mensaje-error">
                {mensaje}
              </p>
            )}
            <p className="acciones">
              <Boton disabled={ocupado} onClick={() => void ejecutar(hacerReserva)}>
                Confirmar la reserva
              </Boton>
              <Boton variante="secundario" className="boton-de-texto" disabled={ocupado} onClick={() => void ejecutar(noSoyYo)}>
                No soy yo
              </Boton>
              {cambiar}
            </p>
          </>
        );
      case "datos_ficha":
        return (
          <>
            <FormularioDeDatos
              datos={datos}
              onDatos={onDatos}
              errores={errores}
              conEmail={false}
              mensaje={mensaje}
              enviando={ocupado}
              textoBoton="Confirmar la reserva"
              textoEnviando="Reservando…"
              enfocar={enfocar}
              onEnviar={alConfirmarFicha}
            />
            <p className="acciones">{cambiar}</p>
          </>
        );
      case "reservando":
        return (
          <p role="status" className="cargando">
            Estamos confirmando tu reserva…
          </p>
        );
      case "falla":
        return <FallaDeReserva slug={slug} falla={paso.falla} onElegirOtro={onElegirOtro} onReintentar={() => void ejecutar(hacerReserva)} cambiar={cambiar} enviando={ocupado} />;
      case "listo":
        return <ResultadoDeReserva reserva={paso.reserva} email={paso.email} slug={slug} zona={zona} onTerminar={onTerminar} />;
    }
  })();

  const enCodigo = paso.tipo === "datos" && acceso.fase.tipo === "codigo";
  const tarjeta = (
    <section className={`paso paso-${paso.tipo === "listo" ? "hecho" : "abierto"} flujo-reserva`} aria-labelledby="flujo-titulo">
      <div className="paso-cabecera">
        <span className="paso-numero" aria-hidden="true">
          {paso.tipo === "listo" ? <Tilde /> : enCodigo ? 5 : 4}
        </span>
        <div className="paso-textos">
          <h2 id="flujo-titulo" ref={titulo} tabIndex={-1}>
            {paso.tipo === "listo" ? (paso.reserva.estado === "pending" ? "Solicitud enviada" : "Reserva confirmada") : enCodigo ? "Ingresá el código" : TITULOS[paso.tipo]}
          </h2>
        </div>
      </div>
      <div className="paso-cuerpo">{cuerpo}</div>
    </section>
  );
  // Con la reserva hecha, lo elegido ya lo dice el resultado.
  if (paso.tipo === "listo") return tarjeta;

  return (
    <div className="pasos-de-reserva">
      <h2 className="titulo-de-reserva">Reservá tu turno</h2>
      <div className="pasos-columna">
        <PasosElegidos negocio={negocio} servicio={servicio} horario={horario} zona={zona} />
        {acceso.fase.tipo === "codigo" && enCodigo && (
          <PasoDeReserva
            numero={4}
            estado="hecho"
            titulo="Tus datos"
            valor={`${normalizarNombre(datos.nombre) ?? ""} · ${acceso.fase.email}`}
          />
        )}
        {tarjeta}
        {paso.tipo === "datos" && !enCodigo && <PasoDeReserva numero={5} estado="futuro" titulo="Código" sinRegion />}
      </div>
      {/* En el celular no se muestra: los pasos hechos ya dicen lo mismo. */}
      <Tarjeta titulo="Tu turno" className="resumen resumen-en-curso">
        <ResumenDelTurno negocio={negocio} servicio={servicio} horario={horario} zona={zona} />
      </Tarjeta>
    </div>
  );
}

/** Datos con la verificación anti-bots: el widget vive solo mientras este paso está en pantalla (el token es de un solo uso). */
function DatosConVerificacion({
  datos,
  onDatos,
  errores,
  mensaje,
  enviando,
  enfocar,
  onEnviar,
  cambiar,
}: {
  datos: DatosDelFormulario;
  onDatos: (d: DatosDelFormulario) => void;
  errores: ErroresDelFormulario;
  mensaje: string | null;
  enviando: boolean;
  enfocar: { campo: CampoDelFormulario } | null;
  onEnviar: (token: string | null) => Promise<ResultadoDeEnvio>;
  cambiar: ReactNode;
}) {
  const turnstile = useTurnstile("pedir_codigo");
  const enviar = async () => {
    if (turnstile.activo && turnstile.token === null) return;
    // El token se gasta al llegar al servidor: una validación local fallida lo conserva, y solo un intento rechazado pide uno nuevo.
    turnstile.tras(await onEnviar(turnstile.token));
  };
  return (
    <>
      <FormularioDeDatos
        datos={datos}
        onDatos={onDatos}
        errores={errores}
        conEmail
        mensaje={mensaje}
        enviando={enviando}
        textoBoton="Enviarme el código"
        textoEnviando="Enviando el código…"
        bloqueado={turnstile.activo && turnstile.token === null}
        extra={turnstile.widget}
        enfocar={enfocar}
        onEnviar={() => void enviar()}
      />
      <p className="acciones">{cambiar}</p>
    </>
  );
}

function FallaDeReserva({
  slug,
  falla,
  onElegirOtro,
  onReintentar,
  cambiar,
  enviando,
}: {
  slug: string;
  falla: FalloAlReservar;
  onElegirOtro: (motivo: string) => void;
  onReintentar: () => void;
  cambiar: ReactNode;
  enviando: boolean;
}) {
  return (
    <>
      <p role="alert" className="mensaje-error">
        {falla.mensaje}
      </p>
      <p className="acciones">
        {(falla.tipo === "ocupado" || falla.tipo === "vencido") && (
          <Boton onClick={() => onElegirOtro(falla.mensaje)}>Elegir otro horario</Boton>
        )}
        {falla.tipo === "nueva_clave" && (
          <>
            <Boton disabled={enviando} onClick={onReintentar}>
              Reservar de nuevo
            </Boton>
            {cambiar}
          </>
        )}
        {falla.tipo === "reintentar" && (
          <>
            <Boton disabled={enviando} onClick={onReintentar}>
              Reintentar
            </Boton>
            {cambiar}
          </>
        )}
        {falla.tipo === "incierto" && (
          <>
            <Boton disabled={enviando} onClick={onReintentar}>
              Reintentar
            </Boton>
            <Link to={`/${slug}/mis-turnos`} className="boton boton-secundario">
              Ver mis turnos
            </Link>
            {cambiar}
          </>
        )}
        {falla.tipo === "politica" && (
          <Boton onClick={() => window.location.reload()}>Recargar la página</Boton>
        )}
        {falla.tipo === "informar" && cambiar}
      </p>
    </>
  );
}

function ResultadoDeReserva({ reserva, email, slug, zona, onTerminar }: { reserva: Reserva; email: string | null; slug: string; zona: string; onTerminar: () => void }) {
  const inicio = instanteDe(reserva.inicio);
  const vence = reserva.vence_en === null ? null : instanteDe(reserva.vence_en);
  const pendiente = reserva.estado === "pending";
  const aviso = avisoDeEmail(reserva.estado, email);
  return (
    <>
      <p role="status" className="resultado">
        {pendiente
          ? "Tu solicitud está pendiente de aprobación del negocio: el turno todavía no está confirmado."
          : "Tu turno está confirmado."}
      </p>
      {aviso !== null && <p className="aviso-email">{aviso}</p>}
      <dl className="resumen-datos">
        <dt>Servicio</dt>
        <dd>{reserva.servicio}</dd>
        <dt>Profesional</dt>
        <dd>{reserva.profesional}</dd>
        {inicio !== null && (
          <>
            <dt>Día y hora</dt>
            <dd>{describirInstante(inicio, zona)}</dd>
          </>
        )}
      </dl>
      {pendiente && vence !== null && (
        <p>
          Si el negocio no la responde antes del {fechaLarga(fechaEnZona(vence, zona))} a las {horaEnZona(vence, zona)} hs, el horario se
          libera.
        </p>
      )}
      <p className="acciones">
        <Link to={`/${slug}/mis-turnos`} className="boton">
          Ver mis turnos
        </Link>
        <Boton variante="secundario" onClick={onTerminar}>
          Hacer otra reserva
        </Boton>
      </p>
    </>
  );
}
