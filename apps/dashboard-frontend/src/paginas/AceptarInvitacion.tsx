import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { aceptarInvitacion } from "../api/auth";
import { useContinuarTrasLogin } from "../auth/useContinuarTrasLogin";
import { ErrorApi } from "../api/cliente";
import { Entrada } from "../compartido/Entrada";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";
import { incumplimientoDePolitica, TEXTO_POLITICA } from "../compartido/contrasena/politicaContrasena";
import { mensajeDeError, useTurnstile } from "../compartido/WidgetTurnstile";

const TEXTO_CONTRASENA_DEBIL =
  "Esa contraseña no sirve: no puede ser común ni repetida, ni una secuencia como 123456789012, ni contener tu email. " +
  "Elegí otra, mejor una frase larga, y volvé a enviar: tenés 15 minutos para reintentar con este mismo enlace.";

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
  const [errorDe, setErrorDe] = useState<{ campo: "password" | "repetida"; texto: string } | null>(null);
  const campoContrasena = useRef<HTMLInputElement>(null);
  const campoRepetida = useRef<HTMLInputElement>(null);

  /** El error queda pegado a su campo, que recibe el foco. */
  function marcar(campo: NonNullable<typeof errorDe>["campo"], texto: string) {
    setErrorDe({ campo, texto });
    ({ password: campoContrasena, repetida: campoRepetida })[campo].current?.focus();
  }
  const errorEn = (campo: NonNullable<typeof errorDe>["campo"]) => (errorDe?.campo === campo ? errorDe.texto : undefined);

  if (!tokenHash) {
    return (
      <Entrada titulo="Te invitaron.">
        <p role="alert">El enlace de invitación no es válido. Pedí que te envíen una invitación nueva.</p>
      </Entrada>
    );
  }

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setErrorDe(null);
    const incumplimiento = incumplimientoDePolitica(password);
    if (incumplimiento) {
      marcar("password", incumplimiento);
      return;
    }
    if (password !== repetida) {
      marcar("repetida", "Las contraseñas no coinciden");
      return;
    }
    setEnviando(true);
    try {
      await continuar(await aceptarInvitacion(tokenHash!, password, turnstile.token ?? undefined));
    } catch (err) {
      const codigo = err instanceof ErrorApi ? err.codigo : "";
      if (codigo === "contrasena_debil") marcar("password", TEXTO_CONTRASENA_DEBIL);
      else if (codigo === "invitacion_invalida") setError("La invitación es inválida o venció. Pedí que te inviten de nuevo.");
      else setError(mensajeDeError(err, "No se pudo aceptar la invitación"));
      turnstile.reiniciar();
      setEnviando(false);
    }
  }

  return (
    <Entrada titulo="Te invitaron.">
      <p>Elegí una contraseña para tu cuenta.</p>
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
        {turnstile.widget}
        {error && <p role="alert">{error}</p>}
        <Boton type="submit" disabled={enviando || (turnstile.activo && !turnstile.token)}>
          {enviando ? "Guardando…" : "Crear mi cuenta"}
        </Boton>
      </form>
    </Entrada>
  );
}
