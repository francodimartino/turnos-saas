import { useEffect, useRef, useState, type FormEvent } from "react";
import { Casilleros } from "./Casilleros";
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

/**
 * Los 6 dígitos que llegaron por email: se envían solos al completar el sexto. Lo escrito se conserva si el código
 * falla: se corrige y se vuelve a enviar.
 */
export function PasoCodigo({ email, vigenciaMin, mensaje, enviando, onConfirmar, onPedirOtro, textoConfirmar = "Confirmar" }: Props) {
  const [codigo, setCodigo] = useState("");
  const formulario = useRef<HTMLFormElement>(null);
  const campo = useRef<HTMLInputElement>(null);
  const completo = codigo.length === 6;

  // Al entrar, al código; tras un rechazo, de nuevo al campo para corregir.
  useEffect(() => {
    campo.current?.focus();
  }, []);
  useEffect(() => {
    if (mensaje !== null) campo.current?.select();
  }, [mensaje]);

  const enviar = (valor: string) => {
    if (valor.length !== 6 || enviando) return;
    // El botón queda deshabilitado mientras se espera: el foco no se cae a la página.
    formulario.current?.focus();
    onConfirmar(valor);
  };

  const alEnviar = (e: FormEvent) => {
    e.preventDefault();
    enviar(codigo);
  };

  return (
    <form ref={formulario} tabIndex={-1} onSubmit={alEnviar} noValidate className="formulario">
      <h3 className="paso-titulo">Revisá tu email</h3>
      <p>
        Mandamos 6 números a <strong className="email-destino">{email}</strong>. El código vale {vigenciaMin} minutos.
      </p>
      {mensaje !== null && (
        <p role="alert" className="mensaje-error">
          {mensaje}
        </p>
      )}
      <Casilleros
        ref={campo}
        valor={codigo}
        soloLectura={enviando}
        onCambio={(valor) => {
          setCodigo(valor);
          if (valor.length === 6) enviar(valor);
        }}
      />
      <div className="acciones">
        <button type="submit" className="ui-boton ui-boton-primario" disabled={!completo || enviando}>
          {enviando ? "Confirmando…" : textoConfirmar}
        </button>
        <button type="button" className="ui-boton ui-boton-contorno" disabled={enviando} onClick={onPedirOtro}>
          Pedir un código nuevo
        </button>
      </div>
    </form>
  );
}
