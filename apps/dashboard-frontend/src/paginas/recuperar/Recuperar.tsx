import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { pedirRecuperacion } from "../../api/auth";
import { Entrada } from "../../compartido/Entrada";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { mensajeDeError, useTurnstile } from "../../compartido/WidgetTurnstile";

/** «Olvidé mi contraseña»: pide el enlace por email. El mensaje es el mismo exista o no la cuenta. */
export function Recuperar() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [enviado, setEnviado] = useState(false);
  const turnstile = useTurnstile("recuperar_contrasena");

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setEnviando(true);
    try {
      await pedirRecuperacion(email, turnstile.token ?? undefined);
      setEnviado(true);
    } catch (err) {
      setError(mensajeDeError(err, "No pudimos enviar el enlace. Probá de nuevo en un rato."));
      turnstile.reiniciar();
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Entrada titulo="¿Te olvidaste?">
      {enviado ? (
        <p role="status">Si ese email tiene cuenta, te llega un enlace. Vence en una hora y se usa una sola vez.</p>
      ) : (
        <>
          <p>Te mandamos un enlace para crear una contraseña nueva.</p>
          <form onSubmit={(e) => void enviar(e)}>
            <Campo
              etiqueta="Email"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            {turnstile.widget}
            {error && <p role="alert">{error}</p>}
            <Boton type="submit" disabled={enviando || (turnstile.activo && !turnstile.token)}>
              {enviando ? "Mandando…" : "Mandame el enlace"}
            </Boton>
          </form>
        </>
      )}
      <p className="entrada-pie">
        <Link to="/login" className="ui-enlace-suelto">Volver</Link>
      </p>
    </Entrada>
  );
}
