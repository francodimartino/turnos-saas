import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { login } from "../api/auth";
import { invitacionConSesion, invitacionPendiente } from "../auth/invitacionPendiente";
import { useContinuarTrasLogin } from "../auth/useContinuarTrasLogin";
import { ErrorApi } from "../api/cliente";
import { Entrada } from "../compartido/Entrada";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";
import { mensajeDeError, useTurnstile } from "../compartido/WidgetTurnstile";

export function Login() {
  const continuar = useContinuarTrasLogin();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [noCoinciden, setNoCoinciden] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const campoContrasena = useRef<HTMLInputElement>(null);
  const turnstile = useTurnstile("login");

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNoCoinciden(false);
    setEnviando(true);
    try {
      // La que ya pasó por una sesión no viaja como propia: se retoma recién cuando se sabe que es la misma persona.
      const invitacion = invitacionConSesion() ? null : invitacionPendiente();
      await continuar(await login(email, password, turnstile.token ?? undefined, invitacion));
    } catch (err) {
      // El mismo texto exista o no la cuenta.
      if (err instanceof ErrorApi && err.codigo === "credenciales_invalidas") {
        setNoCoinciden(true);
        campoContrasena.current?.focus();
      } else setError(mensajeDeError(err, "No se pudo iniciar sesión"));
      turnstile.reiniciar();
      setEnviando(false);
    }
  }

  return (
    <Entrada titulo="Hola de nuevo." proposito="Iniciar sesión">
      {invitacionPendiente() !== null && <p>Ingresá para aceptar la invitación.</p>}
      <form onSubmit={(e) => void enviar(e)}>
        <Campo
          etiqueta="Email"
          type="email"
          autoComplete="username"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Campo
          ref={campoContrasena}
          etiqueta="Contraseña"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={noCoinciden ? "El email o la contraseña no coinciden." : undefined}
        />
        {turnstile.widget}
        {error && <p role="alert">{error}</p>}
        <Boton type="submit" disabled={enviando || (turnstile.activo && !turnstile.token)}>
          {enviando ? "Ingresando…" : "Ingresar"}
        </Boton>
      </form>
      <p className="entrada-pie">
        <Link to="/recuperar" className="ui-enlace-suelto">Olvidé mi contraseña</Link>
      </p>
    </Entrada>
  );
}
