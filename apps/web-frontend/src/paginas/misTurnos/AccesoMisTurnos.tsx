import { useState, type FormEvent } from "react";
import { CampoEmail, ID_CAMPO_EMAIL } from "../../compartido/acceso/CampoEmail";
import { normalizarEmail } from "../../compartido/acceso/codigo";
import { PasoCodigo } from "../../compartido/acceso/PasoCodigo";
import { useAccesoPorCodigo } from "../../compartido/acceso/useAccesoPorCodigo";
import { useTurnstile } from "../../compartido/acceso/WidgetTurnstile";

interface Props {
  slug: string;
  /** Aviso de por qué hay que ingresar (por ejemplo, que la sesión venció). */
  aviso: string | null;
  /** El código abrió la sesión. */
  onSesion: () => void;
}

/** Ingreso a "mis turnos": email, verificación anti-bots y código, los mismos pasos que al reservar. */
export function AccesoMisTurnos({ slug, aviso, onSesion }: Props) {
  const [email, setEmail] = useState("");
  const [errorEmail, setErrorEmail] = useState<string | undefined>(undefined);
  const [mensaje, setMensaje] = useState<string | null>(null);
  const acceso = useAccesoPorCodigo({ slug, onSesion: async () => onSesion() });

  if (acceso.fase.tipo === "codigo") {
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
      email={email}
      onEmail={setEmail}
      error={errorEmail}
      mensaje={mensaje ?? aviso}
      enviando={acceso.enviando}
      onEnviar={async (token) => {
        const normalizado = normalizarEmail(email);
        if (normalizado === null) {
          setErrorEmail(email.trim() === "" ? "Escribí tu email." : "El email no es válido. Revisá que tenga la forma nombre@ejemplo.com.");
          setMensaje(null);
          document.getElementById(ID_CAMPO_EMAIL)?.focus();
          return false;
        }
        setErrorEmail(undefined);
        setMensaje(null);
        const fallo = await acceso.pedir(normalizado, token);
        if (fallo === null) return true;
        if (fallo.campoEmail) setErrorEmail(fallo.mensaje);
        else setMensaje(fallo.mensaje);
        return false;
      }}
    />
  );
}

/** El widget vive solo mientras este paso está en pantalla (el token es de un solo uso). */
function FormularioDeIngreso({
  email,
  onEmail,
  error,
  mensaje,
  enviando,
  onEnviar,
}: {
  email: string;
  onEmail: (v: string) => void;
  error: string | undefined;
  mensaje: string | null;
  enviando: boolean;
  onEnviar: (token: string | null) => Promise<boolean>;
}) {
  const turnstile = useTurnstile();
  const alEnviar = async (e: FormEvent) => {
    e.preventDefault();
    if (enviando) return;
    // El token se usa una sola vez: tras un intento que no salió, hace falta uno nuevo.
    if (!(await onEnviar(turnstile.token))) turnstile.reiniciar();
  };
  return (
    <form className="formulario" noValidate onSubmit={(e) => void alEnviar(e)}>
      <p>Para ver tus turnos, ingresá con el email con el que reservaste. Te mandamos un código.</p>
      {mensaje !== null && (
        <p role="alert" className="mensaje-error">
          {mensaje}
        </p>
      )}
      <CampoEmail valor={email} onCambio={onEmail} error={error} />
      {turnstile.widget}
      <button type="submit" className="boton" disabled={enviando || (turnstile.activo && turnstile.token === null)}>
        {enviando ? "Enviando el código…" : "Enviarme el código"}
      </button>
    </form>
  );
}
