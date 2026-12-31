import { useRef, useState, type ReactNode } from "react";
import type { Negocio } from "../../api/negocios";
import { useTituloAjustado } from "../ui/useTituloAjustado";

/** Solo se muestra un logo que sea una dirección https: lo demás se trata como "sin logo". */
export function urlDeLogoValida(logo: string | null): string | null {
  if (logo === null) return null;
  try {
    return new URL(logo).protocol === "https:" ? logo : null;
  } catch {
    return null;
  }
}

/**
 * Encabezado de las páginas del cliente: el logo (si el negocio tiene y carga), el nombre y la dirección; a la derecha,
 * lo que agregue la pantalla.
 */
export function EncabezadoNegocio({ negocio, derecha }: { negocio: Negocio; derecha?: ReactNode }) {
  const logo = urlDeLogoValida(negocio.logo);
  const titulo = useRef<HTMLHeadingElement>(null);
  useTituloAjustado(titulo);
  return (
    <header className="encabezado-negocio">
      {logo !== null && <Logo key={logo} logo={logo} nombre={negocio.nombre} />}
      <div className="encabezado-textos">
        <h1 ref={titulo}>{negocio.nombre}</h1>
        {negocio.direccion !== null && negocio.direccion.trim() !== "" && <p className="direccion">{negocio.direccion}</p>}
      </div>
      {derecha}
    </header>
  );
}

function Logo({ logo, nombre }: { logo: string; nombre: string }) {
  const [fallo, setFallo] = useState(false);
  if (fallo) return null;
  return (
    <span className="logo">
      <img src={logo} alt={`Logo de ${nombre}`} width={40} height={40} onError={() => setFallo(true)} />
    </span>
  );
}
