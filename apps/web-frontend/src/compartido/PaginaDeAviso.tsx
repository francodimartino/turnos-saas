import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Marco } from "./Marco";

interface Props {
  titulo: string;
  children: ReactNode;
  /** Botón extra antes del enlace al inicio (por ejemplo "Reintentar"). */
  accion?: ReactNode;
}

/** Página con un título, un texto y la salida al inicio: lo común a "no disponible", "no encontrada" y los errores. */
export function PaginaDeAviso({ titulo, children, accion }: Props) {
  return (
    <Marco>
      <h1>{titulo}</h1>
      {children}
      <p className="acciones">
        {accion}
        <Link to="/" className="boton boton-secundario">
          Ir al inicio
        </Link>
      </p>
    </Marco>
  );
}
