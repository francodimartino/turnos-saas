import { useState, type FormEvent } from "react";
import { login, mensajeDeErrorLogin } from "../api/auth";
import { useContinuarTrasLogin } from "../auth/useContinuarTrasLogin";
import { WidgetTurnstile } from "../compartido/WidgetTurnstile";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";
import "./acceso.css";

/** Site key pública de Turnstile. Vacía = sin captcha: no se carga el script ni se envía `turnstile_token`. */
function siteKeyTurnstile(): string {
  return (import.meta.env.VITE_TURNSTILE_SITE_KEY ?? "").trim();
}

export function Login() {
  const continuar = useContinuarTrasLogin();
  const siteKey = siteKeyTurnstile();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState<string | null>(null);
  // Cada token de Turnstile se usa una sola vez: tras un intento fallido se vuelve a montar el widget.
  const [intento, setIntento] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  const faltaCaptcha = siteKey !== "" && token === null;

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (faltaCaptcha) return;
    setError(null);
    setEnviando(true);
    try {
      await continuar(await login(email, password, siteKey !== "" ? (token ?? undefined) : undefined));
    } catch (err) {
      setError(mensajeDeErrorLogin(err));
      setToken(null);
      setIntento((n) => n + 1);
      setEnviando(false);
    }
  }

  return (
    <main className="ui-tarjeta acceso">
      <h1>Iniciar sesión</h1>
      <p>Administración de la plataforma</p>
      <form onSubmit={(e) => void enviar(e)}>
        <Campo etiqueta="Email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <Campo
          etiqueta="Contraseña"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {siteKey !== "" && <WidgetTurnstile key={intento} siteKey={siteKey} alCambiarToken={setToken} />}
        {error && <p role="alert">{error}</p>}
        <Boton type="submit" disabled={enviando || faltaCaptcha}>
          Ingresar
        </Boton>
      </form>
    </main>
  );
}
