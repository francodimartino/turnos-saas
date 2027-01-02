import { useRef, useState, type ReactNode } from "react";
import { Boton } from "./ui/Boton";
import { Hoja } from "./ui/Hoja";
import { useFocoEnError } from "./useFocoEnError";

interface Props {
  titulo: string;
  texto?: string;
  confirmar: string;
  /** Devuelve el mensaje de error para mostrar en la hoja, o `null` (quien la abrió la cierra). */
  alConfirmar: () => Promise<string | null> | null;
  alCerrar: () => void;
  /** Lo que se puede completar antes de confirmar. */
  children?: ReactNode;
}

/** "¿…?" · el botón que confirma · "Volver". Cada apertura empieza sin error y mientras confirma no se cierra. */
export function HojaDeConfirmacion({ titulo, texto, confirmar, alConfirmar, alCerrar, children }: Props) {
  const [trabajando, setTrabajando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ocupado = useRef(false);
  const [contenido, enfocar] = useFocoEnError<HTMLDivElement>();

  async function aceptar() {
    if (ocupado.current) return;
    ocupado.current = true;
    setTrabajando(true);
    setError(null);
    const mensaje = await alConfirmar();
    ocupado.current = false;
    setTrabajando(false);
    if (mensaje !== null) {
      setError(mensaje);
      enfocar();
    }
  }

  return (
    <Hoja titulo={titulo} textoCerrar="Volver" bloqueada={trabajando} alCerrar={alCerrar}>
      <div ref={contenido} className="lista-confirmacion">
        {texto && <p>{texto}</p>}
        {children}
        {error && (
          <p data-resultado tabIndex={-1} role="alert" className="lista-error">
            {error}
          </p>
        )}
        <Boton disabled={trabajando} onClick={() => void aceptar()}>
          {trabajando ? "Confirmando…" : confirmar}
        </Boton>
      </div>
    </Hoja>
  );
}
