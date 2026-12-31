import { useEffect, useRef, useState, type FormEvent } from "react";
import { ErrorApi } from "../../../api/cliente";
import { soloDigitosDelCodigo } from "../../../compartido/acceso/codigo";
import type { FalloAlPedirCodigo } from "../../../compartido/acceso/mensajes";
import { siteKeyTurnstile, useTurnstile } from "../../../compartido/acceso/WidgetTurnstile";
import { FALLA_DE_VERIFICACION, textoDelPedido } from "./mensajes";

/** Segundos entre un envío y el siguiente: solo de la pantalla (el servidor tiene sus propios topes). */
export const ESPERA_DE_REENVIO_SEG = 30;

interface Props {
  email: string;
  vigenciaMin: number;
  /** Mensaje del servidor sobre el último rechazo, si lo hubo. */
  mensaje: string | null;
  enviando: boolean;
  /** Canjea el código; devuelve el rechazo, o `null` si no lo hubo. */
  onConfirmar: (codigo: string) => Promise<unknown>;
  /** Pide otro código al mismo email; devuelve el fallo, o `null` si salió. */
  onReenviar: (token: string | null) => Promise<FalloAlPedirCodigo | null>;
  onCambiarEmail: () => void;
  /** Qué pasa al escribir el código (por defecto, lo de la reserva). */
  despues?: string;
  textoConfirmar?: string;
  textoConfirmando?: string;
}

type Aviso =
  /** El código no sirve: los números quedan seleccionados. */
  | { tipo: "incorrecto"; texto: string }
  /** Ese código ya no se puede usar (venció o se probó demasiado): hay que pedir otro. */
  | { tipo: "gastado"; texto: string }
  | { tipo: "otro"; texto: string };

/** Paso 3: seis casilleros dibujados sobre un solo campo, que admite pegar y se envía al completar el sexto número. */
export function CodigoDeReserva({
  email,
  vigenciaMin,
  mensaje,
  enviando,
  onConfirmar,
  onReenviar,
  onCambiarEmail,
  despues = "El horario queda tuyo cuando confirmás.",
  textoConfirmar = "Confirmar turno",
  textoConfirmando = "Confirmando…",
}: Props) {
  const [codigo, setCodigo] = useState("");
  const [aviso, setAviso] = useState<Aviso | null>(null);
  const [enviadoEn, setEnviadoEn] = useState(() => Date.now());
  const [ahora, setAhora] = useState(enviadoEn);
  const [reenviado, setReenviado] = useState(false);
  const [verificando, setVerificando] = useState(false);
  // Reenviar no es confirmar: mientras sale otro código el botón no dice que está confirmando.
  const [reenviando, setReenviando] = useState(false);
  const campo = useRef<HTMLInputElement>(null);

  const restan = Math.max(0, Math.ceil(ESPERA_DE_REENVIO_SEG - (ahora - enviadoEn) / 1000));
  const esperando = restan > 0;
  useEffect(() => {
    if (!esperando) return;
    const reloj = setInterval(() => setAhora(Date.now()), 1000);
    return () => clearInterval(reloj);
  }, [esperando]);

  const gastado = aviso?.tipo === "gastado";

  const confirmar = async (valor: string) => {
    if (valor.length !== 6 || enviando) return;
    setReenviado(false);
    const rechazo = await onConfirmar(valor);
    if (rechazo === null) {
      setAviso(null);
      return;
    }
    if (rechazo instanceof ErrorApi && rechazo.codigo === "demasiados_intentos") {
      // El servidor ya no admite más pruebas: el código está gastado. La espera, si la informa, es la suya.
      const espera = rechazo.reintentarEnSeg;
      const cuando = espera === null ? "" : ` dentro de ${Math.ceil(espera / 60)} ${espera <= 60 ? "minuto" : "minutos"}`;
      setCodigo("");
      setAviso({ tipo: "gastado", texto: `Probaste muchas veces. Pedí un código nuevo${cuando}.` });
    } else if (rechazo instanceof ErrorApi && rechazo.estado === 401) {
      if (Date.now() - enviadoEn >= vigenciaMin * 60_000) {
        setCodigo("");
        setAviso({ tipo: "gastado", texto: "El código venció. Pedí uno nuevo." });
      } else {
        setAviso({ tipo: "incorrecto", texto: "Ese código no es. Revisalo y probá de nuevo." });
      }
    } else {
      // Cualquier otro rechazo (tope con su espera, red, servicio): se muestra lo que dice el servidor.
      setAviso(null);
    }
    campo.current?.focus();
  };

  useEffect(() => {
    if (aviso?.tipo === "incorrecto" && !enviando) campo.current?.select();
  }, [aviso, enviando]);

  const reenviar = async (token: string | null) => {
    setVerificando(false);
    setReenviando(true);
    const fallo = await onReenviar(token);
    setReenviando(false);
    if (fallo !== null) {
      setAviso({ tipo: "otro", texto: textoDelPedido(fallo) });
      return;
    }
    setCodigo("");
    setAviso(null);
    const momento = Date.now();
    setEnviadoEn(momento);
    setAhora(momento);
    setReenviado(true);
    campo.current?.focus();
  };

  const pedirReenvio = () => {
    setReenviado(false);
    setAviso((a) => (a?.tipo === "otro" ? null : a));
    // Cada pedido de código lleva su propia verificación: se muestra una nueva y, resuelta, sale el pedido.
    if (siteKeyTurnstile() !== "") setVerificando(true);
    else void reenviar(null);
  };

  const alEnviar = (e: FormEvent) => {
    e.preventDefault();
    if (gastado) pedirReenvio();
    else void confirmar(codigo);
  };

  const texto = aviso?.texto ?? mensaje;
  return (
    <form onSubmit={alEnviar} noValidate className="formulario">
      <p className="reserva-texto">
        Mandamos 6 números a <strong className="email-destino">{email}</strong>. {despues} El código vale{" "}
        {vigenciaMin} minutos.
      </p>
      {texto !== null && (
        <p role="alert" className="mensaje-error">
          {texto}
        </p>
      )}
      <div className="casilleros" data-seleccionado={aviso?.tipo === "incorrecto" || undefined}>
        {Array.from({ length: 6 }, (_, i) => (
          <span key={i} className="casillero" aria-hidden="true" data-activo={i === Math.min(codigo.length, 5) || undefined}>
            {codigo[i] ?? ""}
          </span>
        ))}
        <input
          ref={campo}
          id="reserva-codigo"
          aria-label="Código de 6 números"
          type="text"
          inputMode="numeric"
          pattern="[0-9]*"
          autoComplete="one-time-code"
          autoCapitalize="none"
          spellCheck={false}
          readOnly={enviando}
          value={codigo}
          onChange={(e) => {
            const valor = soloDigitosDelCodigo(e.target.value);
            if (valor === codigo) return;
            setCodigo(valor);
            setAviso((a) => (a?.tipo === "gastado" ? a : null));
            if (valor.length === 6 && !gastado) void confirmar(valor);
          }}
        />
      </div>
      <button type="submit" className="reserva-principal" disabled={enviando || (!gastado && codigo.length !== 6)}>
        {enviando && !reenviando ? textoConfirmando : gastado ? "Mandame otro código" : textoConfirmar}
      </button>
      {verificando && <VerificacionDeReenvio onToken={(token) => void reenviar(token)} />}
      {reenviado && (
        <p role="status" className="reserva-texto reserva-centrado">
          Listo, va otro.
        </p>
      )}
      <div className="reserva-enlaces">
        {restan > 0 ? (
          <span className="reserva-espera">Reenviar en {restan} s</span>
        ) : (
          <button type="button" className="reserva-enlace" disabled={enviando || verificando} onClick={pedirReenvio}>
            Reenviar código
          </button>
        )}
        <span aria-hidden="true">·</span>
        <button type="button" className="reserva-enlace" disabled={enviando} onClick={onCambiarEmail}>
          Cambiar email
        </button>
      </div>
    </form>
  );
}

/** Una verificación nueva para el reenvío: apenas entrega el token, se usa. */
function VerificacionDeReenvio({ onToken }: { onToken: (token: string) => void }) {
  const turnstile = useTurnstile("pedir_codigo", FALLA_DE_VERIFICACION);
  const usado = useRef(false);
  useEffect(() => {
    if (turnstile.token === null || usado.current) return;
    usado.current = true;
    onToken(turnstile.token);
  }, [turnstile.token, onToken]);
  return <>{turnstile.widget}</>;
}
