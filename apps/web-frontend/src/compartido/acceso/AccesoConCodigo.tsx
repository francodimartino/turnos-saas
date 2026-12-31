import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { CampoEmail, ID_CAMPO_EMAIL } from "./CampoEmail";
import { normalizarEmail } from "./codigo";
import { PasoCodigo } from "./PasoCodigo";
import { useAccesoPorCodigo } from "./useAccesoPorCodigo";
import { useTurnstile, type ResultadoDeEnvio } from "./WidgetTurnstile";

interface Props {
  slug: string;
  /** Para qué se pide el código (primer párrafo del formulario). */
  introduccion: string;
  /** Aviso de por qué hay que ingresar (por ejemplo, que la sesión venció). */
  aviso: string | null;
  /** El código se canjeó bien; recibe el email con el que se entró (normalizado). */
  onSesion: (email: string) => void | Promise<void>;
  /** Clase del botón que pide el código. */
  claseBoton?: string;
  /** Cómo se dibuja el paso del código, si la pantalla tiene el suyo. */
  pasoDeCodigo?: (acceso: ReturnType<typeof useAccesoPorCodigo>, email: string, vigenciaMin: number) => ReactNode;
  /** Avisa si hay un pedido en vuelo (para quien no puede cerrarse mientras tanto). Debe ser estable entre renders. */
  onEnviando?: (enviando: boolean) => void;
  /** Cómo se canjea el código; por defecto abre la sesión (ver `useAccesoPorCodigo`). */
  canjear?: (slug: string, email: string, codigo: string, senal: AbortSignal) => Promise<unknown>;
}

/** Ingreso por código de las pantallas con sesión (mis turnos, mis datos): email, verificación anti-bots y código, los mismos pasos que al reservar. */
export function AccesoConCodigo({ slug, introduccion, aviso, onSesion, onEnviando, canjear, claseBoton, pasoDeCodigo }: Props) {
  const [email, setEmail] = useState("");
  const [errorEmail, setErrorEmail] = useState<string | undefined>(undefined);
  const [mensaje, setMensaje] = useState<string | null>(null);
  const acceso = useAccesoPorCodigo({ slug, onSesion: async () => onSesion(normalizarEmail(email) ?? ""), canjear });
  useEffect(() => onEnviando?.(acceso.enviando), [acceso.enviando, onEnviando]);

  if (acceso.fase.tipo === "codigo") {
    if (pasoDeCodigo !== undefined) return pasoDeCodigo(acceso, acceso.fase.email, acceso.fase.vigenciaMin);
    return (
      <PasoCodigo
        email={acceso.fase.email}
        vigenciaMin={acceso.fase.vigenciaMin}
        mensaje={acceso.mensaje}
        enviando={acceso.enviando}
        onConfirmar={(codigo) => void acceso.confirmar(codigo)}
        onPedirOtro={acceso.pedirOtro}
      />
    );
  }
  return (
    <FormularioDeIngreso
      introduccion={introduccion}
      claseBoton={claseBoton}
      email={email}
      onEmail={setEmail}
      error={errorEmail}
      mensaje={mensaje ?? aviso}
      enviando={acceso.enviando}
      onEnviar={async (token): Promise<ResultadoDeEnvio> => {
        const normalizado = normalizarEmail(email);
        if (normalizado === null) {
          setErrorEmail(email.trim() === "" ? "Escribí tu email." : "El email no es válido. Revisá que tenga la forma nombre@ejemplo.com.");
          setMensaje(null);
          document.getElementById(ID_CAMPO_EMAIL)?.focus();
          return "sin_enviar";
        }
        setErrorEmail(undefined);
        setMensaje(null);
        const fallo = await acceso.pedir(normalizado, token);
        if (fallo === null) return "enviado";
        if (fallo.campoEmail) setErrorEmail(fallo.mensaje);
        else setMensaje(fallo.mensaje);
        return "rechazado";
      }}
    />
  );
}

/** El widget vive solo mientras este paso está en pantalla (el token es de un solo uso). */
function FormularioDeIngreso({
  introduccion,
  claseBoton = "ui-boton ui-boton-primario",
  email,
  onEmail,
  error,
  mensaje,
  enviando,
  onEnviar,
}: {
  introduccion: string;
  claseBoton: string | undefined;
  email: string;
  onEmail: (v: string) => void;
  error: string | undefined;
  mensaje: string | null;
  enviando: boolean;
  onEnviar: (token: string | null) => Promise<ResultadoDeEnvio>;
}) {
  const turnstile = useTurnstile("pedir_codigo");
  const alEnviar = async (e: FormEvent) => {
    e.preventDefault();
    if (enviando) return;
    if (turnstile.activo && turnstile.token === null) return;
    // El token se gasta al llegar al servidor: una validación local fallida lo conserva, y solo un intento rechazado pide uno nuevo.
    const formulario = e.currentTarget as HTMLFormElement;
    // El botón queda deshabilitado mientras se espera: el foco no se cae a la página.
    formulario.focus();
    turnstile.tras(await onEnviar(turnstile.token));
  };
  return (
    <form className="formulario" tabIndex={-1} noValidate onSubmit={(e) => void alEnviar(e)}>
      <p>{introduccion}</p>
      {mensaje !== null && (
        <p role="alert" className="mensaje-error">
          {mensaje}
        </p>
      )}
      <CampoEmail valor={email} onCambio={onEmail} error={error} ayuda="" />
      {turnstile.widget}
      <button type="submit" className={claseBoton} disabled={enviando || (turnstile.activo && turnstile.token === null)}>
        {enviando ? "Mandando…" : "Mandame el código"}
      </button>
    </form>
  );
}
