import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { fijarContrasena } from "../../api/auth";
import { ErrorApi } from "../../api/cliente";
import { incumplimientoDePolitica, TEXTO_POLITICA } from "../../compartido/politicaContrasena";
import { mensajeDeError, useTurnstile } from "../../compartido/WidgetTurnstile";

/** Token del fragmento `#token_hash=...` (nunca viaja al servidor al abrir el enlace). null si falta o está vacío. */
function enlaceDelFragmento(fragmento: string): string | null {
  const token = new URLSearchParams(fragmento.replace(/^#/, "")).get("token_hash");
  return token === null || token.trim() === "" ? null : token.trim();
}

/**
 * Destino del email de recuperación (`/recuperar/nueva#token_hash=...`). Lee el token, lo saca de la URL enseguida y
 * lo guarda solo en memoria. No abre sesión: al terminar se ingresa con la contraseña nueva.
 */
export function NuevaContrasena() {
  // La lectura es pura (sirve para el doble render de desarrollo); el fragmento se limpia en el efecto.
  const [tokenHash] = useState(() => enlaceDelFragmento(window.location.hash));
  const [password, setPassword] = useState("");
  const [repetida, setRepetida] = useState("");
  const [codigo, setCodigo] = useState("");
  const [pideCodigo, setPideCodigo] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [enlaceGastado, setEnlaceGastado] = useState<string | null>(null);
  const [otrasCerradas, setOtrasCerradas] = useState<boolean | null>(null);
  const [enviando, setEnviando] = useState(false);
  const turnstile = useTurnstile("nueva_contrasena");

  useEffect(() => {
    if (window.location.hash !== "") {
      window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    }
  }, []);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (tokenHash === null) return;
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
      const r = await fijarContrasena(tokenHash, password, pideCodigo ? codigo : undefined, turnstile.token ?? undefined);
      setOtrasCerradas(r.otras_sesiones_cerradas);
    } catch (err) {
      const codigoDeError = err instanceof ErrorApi ? err.codigo : "";
      const mensaje = mensajeDeError(err, "No pudimos cambiar la contraseña. Probá de nuevo en un rato.");
      // Con `demasiados_codigos` el enlace ya se gastó; el tope por IP (`demasiados_intentos`) deja reintentar.
      if (codigoDeError === "enlace_invalido" || codigoDeError === "demasiados_codigos") setEnlaceGastado(mensaje);
      else if (codigoDeError === "codigo_mfa_requerido") setPideCodigo(true);
      else setError(mensaje);
      turnstile.reiniciar();
    } finally {
      setEnviando(false);
    }
  }

  const titulo = <h1>Elegir contraseña nueva</h1>;

  if (tokenHash === null || enlaceGastado !== null) {
    return (
      <main className="tarjeta">
        {titulo}
        <p role="alert">{enlaceGastado ?? "El enlace para recuperar la contraseña no es válido."}</p>
        <p>
          <Link to="/recuperar" className="ui-enlace-suelto">Pedir otro enlace</Link>
        </p>
      </main>
    );
  }

  if (otrasCerradas !== null) {
    return (
      <main className="tarjeta">
        {titulo}
        <p role="status">
          Cambiaste tu contraseña.{" "}
          {otrasCerradas
            ? "Cerramos tus sesiones abiertas: ingresá con la contraseña nueva."
            : "Pero no pudimos cerrar tus otras sesiones: ingresá y cambiala de nuevo desde Mi cuenta."}
        </p>
        <p>
          {/* Carga completa: las cookies de sesión de este navegador ya no valen. */}
          <a href="/login" className="ui-enlace-suelto">Ingresar</a>
        </p>
      </main>
    );
  }

  return (
    <main className="tarjeta">
      {titulo}
      <p>{TEXTO_POLITICA}</p>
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
        {pideCodigo && (
          <>
            <p>Tu cuenta tiene verificación en dos pasos: ingresá el código de tu app de autenticación.</p>
            <label>
              Código de verificación
              <input
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="\d{6}"
                maxLength={6}
                required
                value={codigo}
                onChange={(e) => setCodigo(e.target.value)}
              />
            </label>
          </>
        )}
        {turnstile.widget}
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={enviando || (turnstile.activo && !turnstile.token)}>
          Guardar contraseña
        </button>
      </form>
    </main>
  );
}
