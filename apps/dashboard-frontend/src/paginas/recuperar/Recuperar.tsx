import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { pedirRecuperacion } from "../../api/auth";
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
    <main className="tarjeta">
      <h1>Recuperar contraseña</h1>
      {enviado ? (
        <p role="status">
          Si hay una cuenta con ese email, te mandamos un enlace para elegir una contraseña nueva. Vence en una hora y se
          usa una sola vez.
        </p>
      ) : (
        <form onSubmit={(e) => void enviar(e)}>
          <label>
            Email
            <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          {turnstile.widget}
          {error && <p role="alert">{error}</p>}
          <button type="submit" disabled={enviando || (turnstile.activo && !turnstile.token)}>
            Enviarme el enlace
          </button>
        </form>
      )}
      <p>
        <Link to="/login" className="ui-enlace-suelto">Volver a ingresar</Link>
      </p>
    </main>
  );
}
