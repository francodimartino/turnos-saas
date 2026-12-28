import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { aceptarInvitacion } from "../api/auth";
import { useContinuarTrasLogin } from "../auth/useContinuarTrasLogin";
import { incumplimientoDePolitica } from "../compartido/politicaContrasena";
import { mensajeDeError, useTurnstile } from "../compartido/WidgetTurnstile";

/**
 * Destino del mail de invitación (`?token_hash=...`): el invitado elige su contraseña y queda con sesión abierta.
 * El token se guarda solo en memoria y se saca de la URL apenas se lee, para que no quede en el historial del navegador.
 */
export function AceptarInvitacion() {
  const [params] = useSearchParams();
  // La lectura es pura (sirve para el doble render de desarrollo); la URL se limpia en el efecto.
  const [tokenHash] = useState<string | null>(() => params.get("token_hash"));
  useEffect(() => {
    const actual = new URLSearchParams(window.location.search);
    if (actual.has("token_hash")) {
      actual.delete("token_hash");
      const resto = actual.toString();
      window.history.replaceState(
        window.history.state,
        "",
        window.location.pathname + (resto === "" ? "" : `?${resto}`) + window.location.hash,
      );
    }
  }, []);
  const continuar = useContinuarTrasLogin();
  const [password, setPassword] = useState("");
  const [repetida, setRepetida] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const turnstile = useTurnstile("aceptar_invitacion");

  if (!tokenHash) {
    return (
      <main className="tarjeta">
        <h1>Invitación</h1>
        <p role="alert">El enlace de invitación no es válido. Pedí que te envíen una invitación nueva.</p>
      </main>
    );
  }

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const incumplimiento = incumplimientoDePolitica(password);
    if (incumplimiento) {
      setError(incumplimiento);
      return;
    }
    if (password !== repetida) {
      setError("Las contraseñas no coinciden");
      return;
    }
    setEnviando(true);
    try {
      await continuar(await aceptarInvitacion(tokenHash!, password, turnstile.token ?? undefined));
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo aceptar la invitación"));
      turnstile.reiniciar();
      setEnviando(false);
    }
  }

  return (
    <main className="tarjeta">
      <h1>Aceptar invitación</h1>
      <p>Elegí una contraseña para tu cuenta.</p>
      <form onSubmit={(e) => void enviar(e)}>
        <label>
          Contraseña nueva
          <input
            type="password"
            autoComplete="new-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <label>
          Repetí la contraseña
          <input
            type="password"
            autoComplete="new-password"
            required
            value={repetida}
            onChange={(e) => setRepetida(e.target.value)}
          />
        </label>
        {turnstile.widget}
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={enviando || (turnstile.activo && !turnstile.token)}>
          Crear cuenta
        </button>
      </form>
    </main>
  );
}
