import { useRef, useState, type FormEvent } from "react";
import { cargarTelegram } from "../../api/panel";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { Tarjeta } from "../../compartido/ui/Tarjeta";
import { mensajeDeError } from "../../compartido/useCarga";

const FORMATO_TOKEN = /^\d+:[A-Za-z0-9_-]+$/;
const FORMATO_SECRETO = /^[A-Za-z0-9_-]{64,256}$/;
const ALFABETO = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";

/** Secreto aleatorio de 64 caracteres [A-Za-z0-9_-] (64 símbolos: 256 es múltiplo de 64, sin sesgo). */
export function generarSecretoWebhook(largo = 64): string {
  const bytes = crypto.getRandomValues(new Uint8Array(largo));
  return Array.from(bytes, (b) => ALFABETO[b % ALFABETO.length]).join("");
}

/**
 * Valida el formulario y arma el `secret` que espera el bot: el JSON `{bot_token, webhook_secret}`.
 * Si el secreto del webhook viene vacío se genera uno. Devuelve el error de validación o el resultado.
 */
export function armarCredencial(
  token: string,
  secretoWebhook: string,
): { error: string } | { secret: string; webhookSecret: string } {
  const bot_token = token.trim();
  if (!FORMATO_TOKEN.test(bot_token)) {
    return {
      error: "El token del bot no tiene el formato esperado: números, dos puntos y letras, como 123456:ABC… (lo da @BotFather).",
    };
  }
  const elegido = secretoWebhook.trim();
  if (elegido !== "" && !FORMATO_SECRETO.test(elegido)) {
    return { error: "El secreto del webhook debe tener entre 64 y 256 caracteres: solo letras, números, _ y -. Mínimo 64." };
  }
  const webhook_secret = elegido === "" ? generarSecretoWebhook() : elegido;
  return { secret: JSON.stringify({ bot_token, webhook_secret }), webhookSecret: webhook_secret };
}

/**
 * Carga de la credencial del bot de Telegram del tenant. Es de solo escritura: los valores se mandan y los campos se
 * vacían; el backend nunca los devuelve. Tras guardar se muestran una sola vez el identificador del webhook y el
 * secreto del webhook usado, porque hay que registrarlo en Telegram y no se puede volver a ver.
 */
export function SeccionTelegram({ tenantId }: { tenantId: string }) {
  const [token, setToken] = useState("");
  const [secretoWebhook, setSecretoWebhook] = useState("");
  const [error, setError] = useState<{ campo: "token" | "secreto" | null; texto: string } | null>(null);
  const campoToken = useRef<HTMLInputElement>(null);
  const campoSecreto = useRef<HTMLInputElement>(null);
  const [resultado, setResultado] = useState<{ webhookKey: string; webhookSecret: string } | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const reautenticar = useReautenticar();

  async function guardar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setResultado(null);
    const credencial = armarCredencial(token, secretoWebhook);
    if ("error" in credencial) {
      const campo = credencial.error.startsWith("El token") ? "token" : "secreto";
      setError({ campo, texto: credencial.error });
      (campo === "token" ? campoToken : campoSecreto).current?.focus();
      return;
    }
    setOcupado(true);
    try {
      const r = await reautenticar(() => cargarTelegram(tenantId, credencial.secret));
      setResultado({ webhookKey: r.webhook_key, webhookSecret: credencial.webhookSecret });
      setToken("");
      setSecretoWebhook("");
    } catch (err) {
      if (esAccionCancelada(err)) {
        // No se guardó nada: los datos quedan en el formulario para reintentar.
        setError({ campo: null, texto: "Cancelaste la verificación: la credencial no se guardó." });
      } else {
        setError({ campo: null, texto: mensajeDeError(err) });
        // Un error del servidor no deja el secreto en los campos ni en el estado del formulario.
        setToken("");
        setSecretoWebhook("");
      }
    } finally {
      setOcupado(false);
    }
  }

  return (
    <Tarjeta titulo="Bot de Telegram">
      <form onSubmit={(e) => void guardar(e)} noValidate>
        <p>La credencial se guarda cifrada y no se puede volver a ver. Cargar una nueva reemplaza la anterior.</p>
        <Campo
          ref={campoToken}
          etiqueta="Token del bot"
          ayuda="Lo da @BotFather al crear el bot. Tiene el formato 123456:ABC…"
          type="password"
          autoComplete="off"
          required
          value={token}
          error={error?.campo === "token" ? error.texto : undefined}
          onChange={(e) => setToken(e.target.value)}
        />
        <Campo
          ref={campoSecreto}
          etiqueta="Secreto del webhook (opcional)"
          ayuda="De 64 a 256 caracteres: letras, números, _ y -. Si lo dejás vacío se genera uno aleatorio."
          type="password"
          autoComplete="off"
          value={secretoWebhook}
          error={error?.campo === "secreto" ? error.texto : undefined}
          onChange={(e) => setSecretoWebhook(e.target.value)}
        />
        <Boton type="submit" disabled={ocupado || token === ""}>
          {ocupado ? "Guardando…" : "Guardar credencial"}
        </Boton>
        {resultado && (
          <div role="status">
            <p>
              Credencial guardada. Identificador del webhook: <code>{resultado.webhookKey}</code>
            </p>
            <p>
              Secreto del webhook: <code>{resultado.webhookSecret}</code>
            </p>
            <p>Copialo ahora: no se puede volver a ver. Es el que se registra en Telegram (setWebhook) y en el simulador.</p>
          </div>
        )}
        {error && error.campo === null && <p role="alert">{error.texto}</p>}
      </form>
    </Tarjeta>
  );
}
