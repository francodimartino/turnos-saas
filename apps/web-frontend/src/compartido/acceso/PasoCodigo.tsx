import { useEffect, useRef, useState, type FormEvent } from "react";
import { soloDigitosDelCodigo } from "./codigo";
import "./formularios.css";

interface Props {
  email: string;
  vigenciaMin: number;
  mensaje: string | null;
  enviando: boolean;
  onConfirmar: (codigo: string) => void;
  /** Volver a pedir un código (con la verificación anti-bots). */
  onPedirOtro: () => void;
  /** Texto del botón que confirma (cada pantalla dice para qué es el código). */
  textoConfirmar?: string;
}

/** Los 6 dígitos que llegaron por email. Lo escrito se conserva si el código falla: se corrige y se vuelve a enviar. */
export function PasoCodigo({ email, vigenciaMin, mensaje, enviando, onConfirmar, onPedirOtro, textoConfirmar = "Confirmar" }: Props) {
  const [codigo, setCodigo] = useState("");
  const campo = useRef<HTMLInputElement>(null);
  const completo = codigo.length === 6;

  // Tras un rechazo, el foco vuelve al campo para corregir.
  useEffect(() => {
    if (mensaje !== null) campo.current?.focus();
  }, [mensaje]);

  const alEnviar = (e: FormEvent) => {
    e.preventDefault();
    if (completo && !enviando) onConfirmar(codigo);
  };

  return (
    <form onSubmit={alEnviar} noValidate className="formulario">
      <p>
        Te mandamos un código de 6 números a <strong className="email-destino">{email}</strong>. Vale {vigenciaMin} minutos.
      </p>
      {mensaje !== null && (
        <p role="alert" className="mensaje-error">
          {mensaje}
        </p>
      )}
      <div className="campo">
        <label htmlFor="reserva-codigo">Código</label>
        <input
          ref={campo}
          id="reserva-codigo"
          className="campo-codigo"
          type="text"
          inputMode="numeric"
          pattern="[0-9]*"
          autoComplete="one-time-code"
          autoCapitalize="none"
          spellCheck={false}
          value={codigo}
          onChange={(e) => setCodigo(soloDigitosDelCodigo(e.target.value))}
        />
      </div>
      <div className="acciones">
        <button type="submit" className="boton" disabled={!completo || enviando}>
          {enviando ? "Confirmando…" : textoConfirmar}
        </button>
        <button type="button" className="boton boton-secundario" disabled={enviando} onClick={onPedirOtro}>
          Pedir un código nuevo
        </button>
      </div>
    </form>
  );
}
