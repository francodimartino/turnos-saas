import type { Ref } from "react";
import { ID_CAMPO_CODIGO, soloDigitosDelCodigo } from "./codigo";
import "./formularios.css";

interface Props {
  valor: string;
  /** Se llama con los dígitos (hasta 6) cuando cambian. */
  onCambio: (valor: string) => void;
  soloLectura: boolean;
  /** El código no sirve: los números quedan marcados para escribir encima. */
  seleccionado?: boolean;
  ref?: Ref<HTMLInputElement>;
}

/** Seis casilleros dibujados sobre un solo campo, que admite pegar y autocompletar el código del mensaje. */
export function Casilleros({ valor, onCambio, soloLectura, seleccionado = false, ref }: Props) {
  return (
    <div className="casilleros" data-seleccionado={seleccionado || undefined}>
      {Array.from({ length: 6 }, (_, i) => (
        <span key={i} className="casillero" aria-hidden="true" data-activo={i === Math.min(valor.length, 5) || undefined}>
          {valor[i] ?? ""}
        </span>
      ))}
      <input
        ref={ref}
        id={ID_CAMPO_CODIGO}
        aria-label="Código de 6 números"
        type="text"
        inputMode="numeric"
        pattern="[0-9]*"
        autoComplete="one-time-code"
        autoCapitalize="none"
        spellCheck={false}
        readOnly={soloLectura}
        value={valor}
        onChange={(e) => {
          const digitos = soloDigitosDelCodigo(e.target.value);
          if (digitos !== valor) onCambio(digitos);
        }}
      />
    </div>
  );
}
