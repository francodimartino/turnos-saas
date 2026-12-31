import { useCallback, useEffect, useRef, useState } from "react";
import { ErrorApi } from "../../../../api/cliente";
import { anotarEnEspera, borrarPedidoEnEspera, verPedidosEnEspera, type Franja, type PedidoDeEspera } from "../../../../api/espera";
import { ahoraDelServidor } from "../../../../api/relojDelServidor";
import { cerrarSesion } from "../../../../api/sesion";
import { AccesoConCodigo } from "../../../../compartido/acceso/AccesoConCodigo";
import { ID_CAMPO_EMAIL } from "../../../../compartido/acceso/CampoEmail";
import { normalizarEmail } from "../../../../compartido/acceso/codigo";
import { useAccesoPorCodigo } from "../../../../compartido/acceso/useAccesoPorCodigo";
import type { ResultadoDeEnvio } from "../../../../compartido/acceso/WidgetTurnstile";
import { fechaEnZona, fechaLarga } from "../../../../compartido/horarios/fechas";
import { mensajeAlCerrarSesion } from "../../../../compartido/mensajesDeError";
import { motivoDeNoVer, NoSabemos } from "../../../../compartido/NoSabemos";
import { resultadoIncierto } from "../../../../compartido/turnos";
import { VERSION_POLITICA } from "../../../../politica";
import { CodigoDeReserva } from "../CodigoDeReserva";
import { DatosConVerificacion } from "../DatosConVerificacion";
import { normalizarNombre, validarDatos, type CampoDelFormulario, type ErroresDelFormulario } from "../datos";
import { FormularioDeDatos } from "../FormularioDeDatos";
import { textoDelPedido } from "../mensajes";
import { Hoja } from "../talon/Hoja";
import { normalizarTelefono } from "../../../../compartido/telefono";
import { useDuenoDeLoEscrito, type LoEscrito } from "../useLoEscrito";
import { sesionConLoEscrito, useSesionDelNegocio } from "../useSesionDelNegocio";
import { useUnoALaVez } from "../useUnoALaVez";
import { Cargando } from "./Cargando";
import { falloAlAnotar, mensajeAlDarDeBaja, type FalloAlAnotar } from "./mensajes";
import { FRANJAS, PedidosDeEspera } from "./PedidosDeEspera";
import { usePedidosEnEspera } from "./usePedidosEnEspera";
import "./espera.css";

const BOTON = "Anotarme en la lista de espera";
const ANOTANDO = "Anotando…";
const ORDEN_DE_CAMPOS: CampoDelFormulario[] = ["nombre", "telefono", "email", "aceptaPolitica"];

interface Props {
  slug: string;
  zona: string;
  servicio: { id: string; nombre: string };
  /** `id` nulo es "cualquiera". */
  profesional: { id: string | null; nombre: string };
  /** El día que se venía mirando (`AAAA-MM-DD`). */
  diaInicial: string;
  /** Último día que se puede reservar, si la consulta de horarios ya llegó a él. */
  ultimaFecha: string | null;
  /** Se sabe que ese día no tiene ningún horario libre. */
  sinLugar: (dia: string) => boolean;
  /** Lo escrito lo comparte con la reserva y vive en memoria, en quien monta esto. */
  /** Lo escrito y de quién es, compartido con la reserva. */
  lo: LoEscrito;
  onCerrar: () => void;
}

/**
 * La lista de espera, en una hoja sobre la frase: día y franja, los mismos datos, consentimiento y código por email de la
 * reserva, y con sesión los pedidos propios con su baja. La app no avisa sola cuando se libera un lugar: los textos no lo
 * prometen.
 */
export function HojaDeEspera({ slug, zona, servicio, profesional, diaInicial, ultimaFecha, sinLugar, lo, onCerrar }: Props) {
  const { datos, setDatos: onDatos } = lo;
  const { sesion, setSesion, recargar } = useSesionDelNegocio(slug);
  const { enviando, ejecutar } = useUnoALaVez();
  const [franja, setFranja] = useState<Franja>("manana");
  const [dia, setDia] = useState(diaInicial);
  const [diaDeApertura] = useState(diaInicial);
  const [errorDia, setErrorDia] = useState<string | null>(null);
  const [ficha, setFicha] = useState<"datos" | "consentimiento" | null>(null);
  const [errores, setErrores] = useState<ErroresDelFormulario>({});
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [falla, setFalla] = useState<FalloAlAnotar | null>(null);
  const [enfocar, setEnfocar] = useState<{ campo: CampoDelFormulario } | null>(null);
  const [enfocarDia, setEnfocarDia] = useState<object | null>(null);
  const [hecho, setHecho] = useState<PedidoDeEspera | null>(null);
  const [ingresando, setIngresando] = useState(false);
  const [ingresoEnVuelo, setIngresoEnVuelo] = useState(false);
  const [borrando, setBorrando] = useState<string | null>(null);
  const [baja, setBaja] = useState<{ tipo: "hecho" | "error"; mensaje: string } | null>(null);
  const [bajas, setBajas] = useState(0);
  /** No se sabe si la última baja se hizo. */
  const [bajaSinSaber, setBajaSinSaber] = useState(false);

  const conSesion = sesion !== null && sesion !== "error" && sesion.autenticada ? sesion : null;
  const anotarAlTenerSesion = useRef<(senal: AbortSignal) => Promise<void>>(async () => {});
  const acceso = useAccesoPorCodigo({ slug, onSesion: (senal) => anotarAlTenerSesion.current(senal) });
  // Cambia cada vez que se deja de ser quien se era: lo que responda un pedido de antes se descarta.
  const vuelta = useRef(0);
  useDuenoDeLoEscrito(lo, sesion);
  const trabajando = enviando || acceso.enviando || ingresoEnVuelo;

  const errorDelDia = (): string | null => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dia)) return "Elegí el día.";
    if (dia < fechaEnZona(ahoraDelServidor(), zona)) return "Elegí un día de hoy en adelante.";
    if (ultimaFecha !== null && dia > ultimaFecha) return `Elegí un día hasta el ${fechaLarga(ultimaFecha)}.`;
    return null;
  };
  /** Marca el día si no sirve y le lleva el foco; `true` si sirve. */
  const revisarDia = (): boolean => {
    const error = errorDelDia();
    setErrorDia(error);
    if (error !== null) setEnfocarDia({});
    return error === null;
  };

  const conErrores = (campos: ErroresDelFormulario, texto: string | null = null) => {
    setErrores(campos);
    setMensaje(texto);
    const primero = ORDEN_DE_CAMPOS.find((c) => campos[c] !== undefined);
    if (primero !== undefined) setEnfocar({ campo: primero });
  };
  const limpiar = () => {
    setErrores({});
    setErrorDia(null);
    setMensaje(null);
    setFalla(null);
    setBaja(null);
  };

  /**
   * Se dejó de ser quien se era (la sesión venció o la persona dijo que no es ella): no queda nada suyo en la pantalla, ni
   * lo escrito. Los pedidos los descarta `usePedidosEnEspera` al cambiar la sesión.
   */
  const olvidarPersona = () => {
    vuelta.current += 1;
    limpiar();
    lo.olvidar();
    acceso.pedirOtro();
    setFicha(null);
    setHecho(null);
    setBajaSinSaber(false);
    setSesion({ autenticada: false });
  };
  const alVencerLaSesion = (texto: string) => {
    olvidarPersona();
    setMensaje(texto);
  };
  const pedidos = usePedidosEnEspera(slug, conSesion, () => alVencerLaSesion("Tu sesión venció. Pedí un código nuevo."));

  const anotar = async (senal: AbortSignal) => {
    limpiar();
    const deQuien = vuelta.current;
    // Con el código recién canjeado ya hay sesión: si algo falla, la pantalla pasa a la de confirmar.
    const quedarConfirmando = () => setSesion((s) => sesionConLoEscrito(s, datos));
    try {
      const pedido = await anotarEnEspera(
        slug,
        {
          servicio_id: servicio.id,
          profesional_id: profesional.id,
          dia,
          franja,
          nombre: normalizarNombre(datos.nombre),
          telefono: normalizarTelefono(datos.telefono),
          acepta_politica: datos.aceptaPolitica,
          version_politica: datos.aceptaPolitica ? VERSION_POLITICA : null,
        },
        senal,
      );
      if (senal.aborted || vuelta.current !== deQuien) return;
      quedarConfirmando();
      acceso.pedirOtro();
      setFicha(null);
      setHecho(pedido);
      pedidos.agregar(pedido);
    } catch (e) {
      if (senal.aborted || vuelta.current !== deQuien) return;
      const fallo = falloAlAnotar(e);
      if (fallo.tipo === "sesion") return alVencerLaSesion(fallo.mensaje);
      quedarConfirmando();
      acceso.pedirOtro();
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
      if (fallo.tipo === "dia") {
        setErrorDia(fallo.mensaje);
        setEnfocarDia({});
        return;
      }
      setFalla(fallo);
      // Pudo haber quedado anotado: la lista lo dice.
      if (fallo.tipo === "incierto") pedidos.recargar();
    }
  };
  useEffect(() => {
    anotarAlTenerSesion.current = anotar;
  });

  const darDeBaja = (pedido: PedidoDeEspera) =>
    void ejecutar(async (senal) => {
      setBaja(null);
      setFalla(null);
      setBorrando(pedido.id);
      const deQuien = vuelta.current;
      const yaNoEs = () => senal.aborted || vuelta.current !== deQuien;
      const alCerrarPedido = (resultado: { tipo: "hecho" | "error"; mensaje: string }) => {
        setBaja(resultado);
        setHecho((h) => (h?.id === pedido.id ? null : h));
        pedidos.quitar(pedido.id);
        setBajas((n) => n + 1);
      };
      try {
        await borrarPedidoEnEspera(slug, pedido.id, senal);
        if (!yaNoEs()) alCerrarPedido({ tipo: "hecho", mensaje: "Listo, lo diste de baja." });
      } catch (e) {
        if (yaNoEs()) return;
        if (e instanceof ErrorApi && e.estado === 401) {
          alVencerLaSesion("Tu sesión venció. Pedí un código nuevo.");
        } else if (e instanceof ErrorApi && e.codigo === "no_encontrado") {
          alCerrarPedido({ tipo: "hecho", mensaje: mensajeAlDarDeBaja(e) });
        } else if (resultadoIncierto(e)) {
          setBajaSinSaber(true);
        } else {
          setBaja({ tipo: "error", mensaje: mensajeAlDarDeBaja(e) });
          pedidos.recargar();
        }
      } finally {
        if (!senal.aborted) setBorrando(null);
      }
    });

  /** "Ver cómo quedó" de una baja sin respuesta: vuelve a la hoja con la lista recién leída. */
  const verComoQuedo = async (senal: AbortSignal): Promise<string | null> => {
    try {
      await verPedidosEnEspera(slug, senal);
    } catch (e) {
      if (!(e instanceof ErrorApi && e.estado === 401)) return motivoDeNoVer(e);
    }
    if (senal.aborted) return null;
    setBajaSinSaber(false);
    setHecho(null);
    pedidos.recargar();
    setBajas((n) => n + 1);
    return null;
  };

  const noSoy = () =>
    void ejecutar(async (senal) => {
      try {
        await cerrarSesion(slug, senal);
      } catch (e) {
        if (!senal.aborted) setMensaje(mensajeAlCerrarSesion(e));
        return;
      }
      if (!senal.aborted) olvidarPersona();
    });

  const alPedirCodigo = async (token: string | null): Promise<ResultadoDeEnvio> => {
    const email = normalizarEmail(datos.email) ?? "";
    limpiar();
    if (!revisarDia()) return "sin_enviar";
    const fallo = await acceso.pedir(email, token);
    if (fallo === null) return "enviado";
    conErrores(fallo.campoEmail ? { email: fallo.mensaje } : {}, fallo.campoEmail ? null : textoDelPedido(fallo));
    return "rechazado";
  };

  const confirmar = () => {
    if (ficha !== null) {
      const encontrados = validarDatos(datos, { email: false });
      if (ficha === "consentimiento") {
        delete encontrados.nombre;
        delete encontrados.telefono;
      }
      if (Object.keys(encontrados).length > 0) return conErrores(encontrados);
    }
    if (!revisarDia()) return;
    void ejecutar(anotar);
  };

  const alIngresar = useCallback(() => {
    // El acceso se desmonta al abrirse la sesión: ya no avisa que terminó.
    setIngresoEnVuelo(false);
    setIngresando(false);
    setMensaje(null);
    recargar();
  }, [recargar]);

  const pantalla =
    hecho !== null
      ? "hecho"
      : sesion === null
        ? "comprobando"
        : sesion === "error"
          ? "error"
          : conSesion !== null
            ? "confirmar"
            : ingresando
              ? "ingresar"
              : acceso.fase.tipo === "codigo"
                ? "codigo"
                : "datos";

  // Cada paso nuevo lleva el foco a lo suyo; si se abre con la hoja, el foco es de la hoja.
  const exito = useRef<HTMLParagraphElement>(null);
  const anterior = useRef(pantalla);
  useEffect(() => {
    if (anterior.current === pantalla) return;
    const antes = anterior.current;
    anterior.current = pantalla;
    if (pantalla === "hecho") exito.current?.focus();
    else if (pantalla === "codigo") document.getElementById("reserva-codigo")?.focus();
    else if (pantalla === "ingresar" || (pantalla === "datos" && antes === "codigo")) document.getElementById(ID_CAMPO_EMAIL)?.focus();
  }, [pantalla]);

  const campoDia = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (enfocarDia !== null) campoDia.current?.focus();
  }, [enfocarDia]);

  // La fila dada de baja ya no está: el foco va al título de la lista.
  const tituloDePedidos = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (bajas > 0) tituloDePedidos.current?.focus();
  }, [bajas]);

  const eleccion = (
    <>
      <fieldset className="espera-franjas" disabled={trabajando}>
        <legend className="solo-lectores">Momento del día</legend>
        {FRANJAS.map(([valor, texto]) => (
          <label key={valor} className="opcion espera-franja">
            <input
              type="radio"
              name="espera-franja"
              value={valor}
              checked={franja === valor}
              onChange={() => {
                setFranja(valor);
                setFalla(null);
              }}
            />
            <span>{texto}</span>
          </label>
        ))}
      </fieldset>
      <div className="campo">
        <label htmlFor="espera-dia">Día</label>
        <input
          ref={campoDia}
          id="espera-dia"
          type="date"
          min={fechaEnZona(ahoraDelServidor(), zona)}
          max={ultimaFecha ?? undefined}
          value={dia}
          disabled={trabajando}
          aria-invalid={errorDia !== null ? true : undefined}
          aria-describedby={errorDia !== null ? "espera-error-dia" : undefined}
          onChange={(e) => {
            setDia(e.target.value);
            setErrorDia(null);
            setFalla(null);
          }}
        />
        {errorDia !== null && (
          <p id="espera-error-dia" className="campo-error" role="alert">
            {errorDia}
          </p>
        )}
      </div>
    </>
  );

  const avisos = (
    <>
      {mensaje !== null && (
        <p role="alert" className="mensaje-error">
          {mensaje}
        </p>
      )}
      {falla !== null && (
        <p role="alert" className="mensaje-error">
          {falla.mensaje}
        </p>
      )}
    </>
  );

  const formularioDeFicha = (soloConsentimiento: boolean, texto: string) => (
    <FormularioDeDatos
      datos={datos}
      onDatos={onDatos}
      errores={errores}
      conDatos={!soloConsentimiento}
      conEmail={false}
      mensaje={null}
      enviando={trabajando}
      textoBoton={texto}
      textoEnviando={ANOTANDO}
      enfocar={enfocar}
      onEnviar={confirmar}
    />
  );

  const cuerpo = () => {
    if (pantalla === "hecho") {
      return (
        <p ref={exito} tabIndex={-1} role="status" className="reserva-texto espera-hecho">
          <strong>Listo. Quedaste en la lista de espera.</strong> Si se libera un lugar, el local puede escribirte. El turno no se reserva solo.
        </p>
      );
    }
    if (pantalla === "comprobando") {
      return <Cargando texto="Revisando si ya ingresaste…" bloques={["franjas", "campo", "campo", "boton"]} />;
    }
    if (pantalla === "error") {
      return (
        <>
          <p role="alert" className="mensaje-error">
            No pudimos revisar tu sesión. Revisá tu conexión e intentá de nuevo.
          </p>
          <button type="button" className="reserva-principal" onClick={recargar}>
            Reintentar
          </button>
        </>
      );
    }
    if (pantalla === "ingresar") {
      return (
        <>
          <AccesoConCodigo
            slug={slug}
            introduccion="Para ver o dar de baja tus pedidos, ingresá con tu email."
            aviso={null}
            onSesion={alIngresar}
            onEnviando={setIngresoEnVuelo}
          />
          <button type="button" className="reserva-enlace" disabled={trabajando} onClick={() => setIngresando(false)}>
            Volver
          </button>
        </>
      );
    }
    if (pantalla === "codigo" && acceso.fase.tipo === "codigo") {
      const { email, vigenciaMin } = acceso.fase;
      return (
        <CodigoDeReserva
          email={email}
          vigenciaMin={vigenciaMin}
          mensaje={acceso.mensaje}
          enviando={trabajando}
          despues="Quedás en la lista cuando confirmás."
          textoConfirmar={BOTON}
          textoConfirmando={ANOTANDO}
          onConfirmar={acceso.confirmar}
          onReenviar={(token) => acceso.pedir(email, token)}
          onCambiarEmail={acceso.pedirOtro}
        />
      );
    }
    if (conSesion === null) {
      return (
        <>
          {eleccion}
          <DatosConVerificacion
            datos={datos}
            onDatos={onDatos}
            errores={errores}
            mensaje={mensaje}
            enviando={trabajando}
            enfocar={enfocar}
            textoBoton={BOTON}
            textoEnviando="Mandando…"
            onErrores={conErrores}
            onEnviar={alPedirCodigo}
          />
          <button
            type="button"
            className="reserva-enlace"
            disabled={trabajando}
            onClick={() => {
              limpiar();
              setIngresando(true);
            }}
          >
            Ver o dar de baja mis pedidos
          </button>
        </>
      );
    }
    const propios = conSesion.datos;
    const email = propios?.email ?? conSesion.email;
    const pila = propios?.nombre?.trim().split(/\s+/)[0];
    const texto = falla?.tipo === "incierto" ? "Reintentar" : BOTON;
    return (
      <>
        {eleccion}
        {ficha !== "datos" && (
          <div className="reserva-tarjeta">
            {propios?.nombre && (
              <p>
                <strong>{propios.nombre}</strong>
              </p>
            )}
            {propios?.telefono && <p>{propios.telefono}</p>}
            {email ? <p className="email-destino">{email}</p> : !propios && <p>Ya ingresaste en este dispositivo.</p>}
          </div>
        )}
        {avisos}
        {falla?.tipo === "politica" ? (
          <button type="button" className="reserva-principal" onClick={() => window.location.reload()}>
            Recargar la página
          </button>
        ) : ficha !== null ? (
          formularioDeFicha(ficha === "consentimiento", texto)
        ) : (
          <button type="button" className="reserva-principal" disabled={trabajando} onClick={confirmar}>
            {trabajando && borrando === null ? ANOTANDO : texto}
          </button>
        )}
        <button type="button" className="reserva-enlace" disabled={trabajando} onClick={noSoy}>
          {pila ? `No soy ${pila}` : "No soy yo"}
        </button>
      </>
    );
  };

  return (
    <Hoja titulo={dia === diaDeApertura && sinLugar(dia) ? "No queda nada ese día." : "Lista de espera"} alCerrar={onCerrar} bloqueada={trabajando} className="hoja-espera">
      {bajaSinSaber ? (
        <NoSabemos que="baja" estilo="panel" onVer={verComoQuedo} />
      ) : (
      <div className="espera">
        {pantalla !== "hecho" && pantalla !== "ingresar" && (
          <>
            <p className="reserva-texto">Anotate y, si se libera un lugar, el local puede escribirte.</p>
            <p className="reserva-texto espera-resumen">
              {servicio.nombre} con {profesional.nombre}
            </p>
          </>
        )}
        {cuerpo()}
        {conSesion !== null && (
          <PedidosDeEspera
            pedidos={pedidos.pedidos}
            fallo={pedidos.fallo}
            borrando={borrando}
            deshabilitado={trabajando}
            resultado={baja}
            tituloRef={tituloDePedidos}
            onReintentar={pedidos.recargar}
            onDarDeBaja={darDeBaja}
          />
        )}
      </div>
      )}
    </Hoja>
  );
}
