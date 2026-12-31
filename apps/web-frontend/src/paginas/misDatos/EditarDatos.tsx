import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { ErrorApi } from "../../api/cliente";
import { cambiarEmail, editarMisDatos, pedirCodigoDeEmail, verMisDatos, type CambioDeDatos, type MisDatos } from "../../api/datos";
import { ID_CAMPO_CODIGO, normalizarEmail } from "../../compartido/acceso/codigo";
import { PasoCodigo } from "../../compartido/acceso/PasoCodigo";
import { siteKeyTurnstile, useTurnstile } from "../../compartido/acceso/WidgetTurnstile";
import { motivoDeNoVer, NoSabemos } from "../../compartido/NoSabemos";
import { normalizarTelefono } from "../../compartido/telefono";
import { resultadoIncierto } from "../../compartido/turnos";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { CODIGO_VENCIDO_AL_GUARDAR, esSesionInvalida, falloAlGuardar, pideCodigoReciente, SESION_VENCIDA } from "./mensajes";

/** Lo escrito en el formulario; vive en la pantalla para no perderse si hay que volver a verificar el código. */
export interface Borrador {
  nombre: string;
  telefono: string;
  email: string;
}

interface Props {
  slug: string;
  datos: MisDatos;
  borrador: Borrador | null;
  onBorrador: (borrador: Borrador | null) => void;
  onDatos: (datos: MisDatos) => void;
  /** La sesión venció: ingreso completo. */
  onSinSesion: (aviso: string) => void;
  /** El último código ya es viejo: se verifica de nuevo. */
  onVerificar: (aviso: string) => void;
}

type Errores = Partial<Record<keyof Borrador, string>>;

const SIN_SABER = "No pudimos confirmar si se guardó.";
const SIN_SABER_EMAIL = "No pudimos confirmar si cambió tu email.";

/**
 * Editar el nombre, el WhatsApp y el email. El email se cambia con un código enviado al nuevo. Si la respuesta de un
 * cambio no llega o el servidor falla, se releen los datos y nunca se afirma que no se hizo.
 */
export function EditarDatos({ slug, datos, borrador, onBorrador, onDatos, onSinSesion, onVerificar }: Props) {
  const valores = borrador ?? { nombre: datos.nombre ?? "", telefono: datos.telefono ?? "", email: datos.email ?? "" };
  const [errores, setErrores] = useState<Errores>({});
  const [error, setError] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [codigo, setCodigo] = useState<{ email: string; vigenciaMin: number } | null>(null);
  const [mensajeDeCodigo, setMensajeDeCodigo] = useState<string | null>(null);
  const [guardando, setGuardando] = useState<"guardar" | "confirmar" | null>(null);
  const [foco, setFoco] = useState(0);
  /** No se sabe si un cambio se guardó: cómo ver cómo quedó (devuelve por qué no se pudo). */
  const [duda, setDuda] = useState<{ ver: (senal: AbortSignal) => Promise<string | null> } | null>(null);
  const enCurso = useRef(false);
  const control = useRef<AbortController | null>(null);
  const caja = useRef<HTMLDivElement>(null);
  const campos = useRef<HTMLFormElement>(null);
  // El desafío anti-bots solo hace falta para pedir el código del email nuevo; cada intento rechazado lleva uno nuevo.
  const [token, setToken] = useState<string | null>(null);
  const [desafio, setDesafio] = useState(0);
  const verificacion = siteKeyTurnstile() !== "";

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    return () => c.abort();
  }, []);

  // Terminado un pedido, el foco queda en el campo con el error, en el código si hay que escribirlo, o en el formulario.
  // Antes de pintar: lo que tenía el foco puede haber desaparecido y no tiene que verse en la página.
  useLayoutEffect(() => {
    if (foco === 0) return;
    const sinSaber = caja.current?.querySelector<HTMLElement>(".no-sabemos [tabindex]");
    const invalido = campos.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    (sinSaber ?? invalido ?? caja.current?.querySelector<HTMLElement>(`#${ID_CAMPO_CODIGO}`) ?? caja.current)?.focus();
  }, [foco]);

  /** Saca el paso del código. El foco suele estar ahí adentro: antes pasa a la caja, para que no caiga en la página. */
  const cerrarCodigo = () => {
    caja.current?.focus();
    setCodigo(null);
  };

  const emailEscrito = valores.email.trim().toLowerCase();
  const cambiaEmail = emailEscrito !== (datos.email ?? "").toLowerCase();

  const ejecutar = async (que: "guardar" | "confirmar", tarea: (senal: AbortSignal) => Promise<void>) => {
    const senal = control.current?.signal;
    if (enCurso.current || senal === undefined) return;
    enCurso.current = true;
    // Los botones quedan deshabilitados mientras se espera: el foco no se cae a la página.
    caja.current?.focus();
    setGuardando(que);
    setError(null);
    setAviso(null);
    try {
      await tarea(senal);
    } finally {
      enCurso.current = false;
      if (!senal.aborted) {
        setGuardando(null);
        setFoco((n) => n + 1);
      }
    }
  };

  /** Un rechazo por la sesión o el código viejo cambia de pantalla. */
  const sesionPerdida = (e: unknown): boolean => {
    if (pideCodigoReciente(e)) onVerificar(CODIGO_VENCIDO_AL_GUARDAR);
    else if (esSesionInvalida(e)) onSinSesion(SESION_VENCIDA);
    else return false;
    return true;
  };

  /** Lo que hay que mandar, o los errores de cada campo. */
  const validar = (): { cambio: CambioDeDatos; email: string | null } | null => {
    const nuevos: Errores = {};
    const cambio: CambioDeDatos = {};
    const nombre = valores.nombre.trim();
    if (nombre !== (datos.nombre ?? "")) {
      if (nombre === "") nuevos.nombre = "Decinos tu nombre.";
      else cambio.nombre = nombre;
    }
    const escrito = valores.telefono.trim();
    if (escrito !== (datos.telefono ?? "")) {
      const telefono = normalizarTelefono(escrito);
      if (telefono === null) nuevos.telefono = "Revisá el número de WhatsApp.";
      else if (telefono !== datos.telefono) cambio.telefono = telefono;
    }
    let email: string | null = null;
    if (cambiaEmail) {
      email = normalizarEmail(emailEscrito);
      if (email === null) nuevos.email = "Revisá el email.";
    }
    setErrores(nuevos);
    if (Object.keys(nuevos).length === 0) return { cambio, email };
    setFoco((n) => n + 1);
    return null;
  };

  /** Relee los datos a pedido y `mostrar` dice cómo quedó; la sesión o el código vencidos cambian de pantalla. */
  const verDatos = async (senal: AbortSignal, mostrar: (leidos: MisDatos) => void, alPerder: (e: unknown) => boolean): Promise<string | null> => {
    try {
      const leidos = await verMisDatos(slug, senal);
      if (senal.aborted) return null;
      setDuda(null);
      mostrar(leidos);
      setFoco((n) => n + 1);
    } catch (e) {
      if (!senal.aborted && !alPerder(e)) return motivoDeNoVer(e);
    }
    return null;
  };

  /** Guarda nombre y WhatsApp. `false` si no quedó confirmado (y ya se dijo por qué). */
  const guardarDatos = async (cambio: CambioDeDatos, senal: AbortSignal): Promise<MisDatos | null> => {
    try {
      return await editarMisDatos(slug, cambio, senal);
    } catch (e) {
      if (senal.aborted) return null;
      if (!resultadoIncierto(e)) {
        if (!sesionPerdida(e)) setError(falloAlGuardar(e));
        return null;
      }
      const quedo = (leidos: MisDatos) =>
        (cambio.nombre === undefined || cambio.nombre === null || leidos.nombre === cambio.nombre) && (cambio.telefono === undefined || cambio.telefono === null || leidos.telefono === cambio.telefono);
      const mostrar = (leidos: MisDatos) => {
        onDatos(leidos);
        if (quedo(leidos)) {
          onBorrador(null);
          setAviso("Guardado");
        } else setError(`${SIN_SABER} Fijate cómo quedaron tus datos y probá de nuevo.`);
      };
      const sinSaber = () => setDuda({ ver: (s) => verDatos(s, mostrar, sesionPerdida) });
      try {
        const leidos = await verMisDatos(slug, senal);
        if (senal.aborted) return null;
        if (quedo(leidos)) return leidos;
        sinSaber();
      } catch (otro) {
        if (!senal.aborted && !sesionPerdida(otro)) sinSaber();
      }
      return null;
    }
  };

  const guardar = async (e: FormEvent) => {
    e.preventDefault();
    if (enCurso.current || (cambiaEmail && verificacion && token === null)) return;
    const pedido = validar();
    if (pedido === null) return;
    const { cambio, email } = pedido;
    const hayDatos = Object.keys(cambio).length > 0;
    if (!hayDatos && email === null) {
      setError(null);
      setAviso("No cambiaste ningún dato.");
      return;
    }
    await ejecutar("guardar", async (senal) => {
      let guardado = false;
      if (hayDatos) {
        const nuevos = await guardarDatos(cambio, senal);
        if (nuevos === null || senal.aborted) return;
        guardado = true;
        onDatos(nuevos);
        onBorrador(email === null ? null : { nombre: nuevos.nombre ?? "", telefono: nuevos.telefono ?? "", email: valores.email });
      }
      if (email === null) {
        onBorrador(null);
        setAviso("Guardado");
        return;
      }
      try {
        const enviado = await pedirCodigoDeEmail(slug, email, token, senal);
        if (senal.aborted) return;
        setToken(null);
        setMensajeDeCodigo(null);
        setCodigo({ email, vigenciaMin: enviado.vigencia_minutos });
      } catch (fallo) {
        if (senal.aborted || sesionPerdida(fallo)) return;
        setToken(null);
        setDesafio((n) => n + 1);
        setError(falloAlGuardar(fallo));
      }
      if (guardado) setAviso("Guardamos tu nombre y tu WhatsApp.");
    });
  };

  const confirmarEmail = (digitos: string) =>
    ejecutar("confirmar", async (senal) => {
      if (codigo === null) return;
      const listo = (nuevos: MisDatos) => {
        onDatos(nuevos);
        onBorrador(null);
        cerrarCodigo();
        setAviso("Guardado");
      };
      setMensajeDeCodigo(null);
      try {
        const nuevos = await cambiarEmail(slug, codigo.email, digitos, senal);
        if (!senal.aborted) listo(nuevos);
      } catch (e) {
        if (senal.aborted) return;
        if (resultadoIncierto(e)) {
          const { email } = codigo;
          const mostrar = (leidos: MisDatos) => {
            if (leidos.email?.toLowerCase() === email) listo(leidos);
            else {
              onDatos(leidos);
              cerrarCodigo();
              setError(`${SIN_SABER_EMAIL} Por ahora sigue el anterior.`);
            }
          };
          // Con el cambio hecho, la sesión anterior deja de valer: hay que ingresar para ver cómo quedó.
          const alPerder = (otro: unknown) => {
            if (esSesionInvalida(otro)) onSinSesion(`${SIN_SABER_EMAIL} Ingresá de nuevo para ver cómo quedó.`);
            else if (pideCodigoReciente(otro)) onVerificar(`${SIN_SABER_EMAIL} Confirmá tu código para ver cómo quedó.`);
            else return false;
            return true;
          };
          const sinSaber = () => setDuda({ ver: (s) => verDatos(s, mostrar, alPerder) });
          try {
            const leidos = await verMisDatos(slug, senal);
            if (senal.aborted) return;
            if (leidos.email?.toLowerCase() === email) listo(leidos);
            else sinSaber();
          } catch (otro) {
            if (!senal.aborted && !alPerder(otro)) sinSaber();
          }
          return;
        }
        if (e instanceof ErrorApi && e.codigo === "codigo_invalido") setMensajeDeCodigo("El código no es válido o venció. Revisalo o pedí uno nuevo.");
        else if (e instanceof ErrorApi && e.codigo === "email_no_disponible") {
          cerrarCodigo();
          setError("No pudimos usar ese email. Escribile al negocio para cambiarlo.");
        } else if (!sesionPerdida(e)) setMensajeDeCodigo(falloAlGuardar(e));
      }
    });

  const escribir = (campo: keyof Borrador, valor: string) => {
    onBorrador({ ...valores, [campo]: valor });
    setAviso(null);
    setError(null);
    setErrores((actuales) => ({ ...actuales, [campo]: undefined }));
  };

  return (
    <div ref={caja} tabIndex={-1} className="editar-datos" data-foco-de-respaldo>
      {aviso !== null && (
        <p role="status" className="aviso-resultado">
          {aviso}
        </p>
      )}
      {error !== null && (
        <p role="alert" className="mensaje-error">
          {error}
        </p>
      )}
      {duda !== null ? (
        <NoSabemos que="cambio" estilo="panel" onVer={duda.ver} />
      ) : codigo !== null ? (
        <PasoCodigo
          email={codigo.email}
          vigenciaMin={codigo.vigenciaMin}
          mensaje={mensajeDeCodigo}
          enviando={guardando !== null}
          onConfirmar={(digitos) => void confirmarEmail(digitos)}
          onPedirOtro={() => {
            cerrarCodigo();
            setError(null);
          }}
        />
      ) : (
        <form ref={campos} className="formulario" noValidate onSubmit={(e) => void guardar(e)}>
          <Campo etiqueta="Nombre" autoComplete="name" maxLength={100} readOnly={guardando !== null} value={valores.nombre} error={errores.nombre} onChange={(e) => escribir("nombre", e.target.value)} />
          <Campo etiqueta="WhatsApp" type="tel" autoComplete="tel" maxLength={30} readOnly={guardando !== null} value={valores.telefono} error={errores.telefono} onChange={(e) => escribir("telefono", e.target.value)} />
          <Campo
            etiqueta="Email"
            type="email"
            autoComplete="email"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={254}
            readOnly={guardando !== null}
            ayuda="Si lo cambiás, te pedimos un código."
            value={valores.email}
            error={errores.email}
            onChange={(e) => escribir("email", e.target.value)}
          />
          {cambiaEmail && <Verificacion key={desafio} onToken={setToken} />}
          <Boton type="submit" disabled={guardando !== null || (cambiaEmail && verificacion && token === null)}>
            {guardando !== null ? "Guardando…" : "Guardar"}
          </Boton>
        </form>
      )}
    </div>
  );
}

/** El recuadro anti-bots: entrega su token mientras vale. */
function Verificacion({ onToken }: { onToken: (token: string | null) => void }) {
  const turnstile = useTurnstile("pedir_codigo");
  useEffect(() => {
    onToken(turnstile.token);
  }, [turnstile.token, onToken]);
  return <>{turnstile.widget}</>;
}
