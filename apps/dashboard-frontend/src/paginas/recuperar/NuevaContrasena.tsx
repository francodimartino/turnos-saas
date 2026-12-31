import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { fijarContrasena, obtenerSesion } from "../../api/auth";
import { ErrorApi } from "../../api/cliente";
import { useSesion } from "../../auth/SesionContext";
import { Entrada } from "../../compartido/Entrada";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { incumplimientoDePolitica, TEXTO_POLITICA } from "../../compartido/contrasena/politicaContrasena";
import { useSinSaber } from "../../compartido/useSinSaber";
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
  const navegar = useNavigate();
  const { recargar } = useSesion();
  const duda = useSinSaber();
  const [errorDe, setErrorDe] = useState<{ campo: "password" | "repetida" | "codigo"; texto: string } | null>(null);
  const campoContrasena = useRef<HTMLInputElement>(null);
  const campoRepetida = useRef<HTMLInputElement>(null);
  const campoCodigo = useRef<HTMLInputElement>(null);

  /** El error queda pegado a su campo, que recibe el foco. */
  function marcar(campo: NonNullable<typeof errorDe>["campo"], texto: string) {
    setErrorDe({ campo, texto });
    ({ password: campoContrasena, repetida: campoRepetida, codigo: campoCodigo })[campo].current?.focus();
  }
  const errorEn = (campo: NonNullable<typeof errorDe>["campo"]) => (errorDe?.campo === campo ? errorDe.texto : undefined);

  useEffect(() => {
    if (window.location.hash !== "") {
      window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    }
  }, []);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (tokenHash === null || duda.hoja) return;
    setError(null);
    setErrorDe(null);
    const incumplimiento = incumplimientoDePolitica(password);
    if (incumplimiento) {
      marcar("password", incumplimiento);
      return;
    }
    if (password !== repetida) {
      marcar("repetida", "No coinciden.");
      return;
    }
    setEnviando(true);
    try {
      const r = await fijarContrasena(tokenHash, password, pideCodigo ? codigo : undefined, turnstile.token ?? undefined);
      setOtrasCerradas(r.otras_sesiones_cerradas);
    } catch (err) {
      // Pudo haber cambiado: se comprueba ingresando, con las sesiones que hayan quedado.
      const comprobar = () => void recargar().then(() => navegar("/login", { replace: true }));
      if (duda.preguntar(err, obtenerSesion, comprobar)) return;
      const codigoDeError = err instanceof ErrorApi ? err.codigo : "";
      const mensaje = mensajeDeError(err, "No pudimos cambiar la contraseña. Probá de nuevo en un rato.");
      // Con `demasiados_codigos` el enlace ya se gastó; el tope por IP (`demasiados_intentos`) deja reintentar.
      if (codigoDeError === "enlace_invalido" || codigoDeError === "demasiados_codigos") setEnlaceGastado(mensaje);
      else if (codigoDeError === "codigo_mfa_requerido") setPideCodigo(true);
      else if (codigoDeError === "codigo_mfa_invalido") marcar("codigo", mensaje);
      else if (codigoDeError === "contrasena_debil") marcar("password", mensaje);
      else setError(mensaje);
      turnstile.reiniciar();
    } finally {
      setEnviando(false);
    }
  }

  const titulo = "Nueva contraseña";

  if (tokenHash === null || enlaceGastado !== null) {
    return (
      <Entrada titulo={titulo}>
        <p role="alert">{enlaceGastado ?? "El enlace para recuperar la contraseña no es válido."}</p>
        <p className="entrada-pie">
          <Link to="/recuperar" className="ui-enlace-suelto">Pedir otro enlace</Link>
        </p>
      </Entrada>
    );
  }

  if (otrasCerradas !== null) {
    return (
      <Entrada titulo={titulo}>
        <p role="status">
          Cambiaste tu contraseña.{" "}
          {otrasCerradas
            ? "Cerramos tus sesiones abiertas: ingresá con la contraseña nueva."
            : "Pero no pudimos cerrar tus otras sesiones: ingresá y cambiala de nuevo desde Mi cuenta."}
        </p>
        <p className="entrada-pie">
          {/* Carga completa: las cookies de sesión de este navegador ya no valen. */}
          <a href="/login" className="ui-enlace-suelto">Ingresar</a>
        </p>
      </Entrada>
    );
  }

  return (
    <Entrada titulo={titulo}>
      <p>{TEXTO_POLITICA}</p>
      <form onSubmit={(e) => void enviar(e)}>
        <Campo
          ref={campoContrasena}
          etiqueta="Contraseña nueva"
          type="password"
          autoComplete="new-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={errorEn("password")}
        />
        <Campo
          ref={campoRepetida}
          etiqueta="Repetí la contraseña"
          type="password"
          autoComplete="new-password"
          required
          value={repetida}
          onChange={(e) => setRepetida(e.target.value)}
          error={errorEn("repetida")}
        />
        {pideCodigo && (
          <>
            <p>Tu cuenta tiene verificación en dos pasos: ingresá el código de tu app de autenticación.</p>
            <Campo
              ref={campoCodigo}
              etiqueta="Código de verificación"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="\d{6}"
              maxLength={6}
              required
              value={codigo}
              onChange={(e) => setCodigo(e.target.value)}
              error={errorEn("codigo")}
            />
          </>
        )}
        {turnstile.widget}
        {duda.hoja}
        {error && <p role="alert">{error}</p>}
        <Boton type="submit" disabled={enviando || duda.hoja !== null || (turnstile.activo && !turnstile.token)}>
          {enviando ? "Guardando…" : "Guardar contraseña"}
        </Boton>
      </form>
    </Entrada>
  );
}
