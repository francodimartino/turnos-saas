import { useState } from "react";
import type { Negocio } from "../../api/negocios";

const MAXIMO_DE_NOMBRES = 4;

/** Solo se muestra un logo que sea una dirección https: lo demás se trata como "sin logo". */
export function urlDeLogoValida(logo: string | null): string | null {
  if (logo === null) return null;
  try {
    return new URL(logo).protocol === "https:" ? logo : null;
  } catch {
    return null;
  }
}

function inicialDe(nombre: string): string {
  return (Array.from(nombre.trim())[0] ?? "?").toUpperCase();
}

/** Logo (o la inicial del negocio si no tiene o no carga), nombre, dirección y quiénes atienden. */
export function EncabezadoNegocio({ negocio }: { negocio: Negocio }) {
  const logo = urlDeLogoValida(negocio.logo);
  const nombres = negocio.profesionales.map((p) => p.nombre);
  const visibles = nombres.slice(0, MAXIMO_DE_NOMBRES);
  const resto = nombres.length - visibles.length;
  return (
    <header className="encabezado-negocio">
      <div className="encabezado-contenido">
        <Logo key={logo ?? "sin-logo"} logo={logo} nombre={negocio.nombre} />
        <div className="encabezado-textos">
          <h1>{negocio.nombre}</h1>
          {negocio.direccion !== null && negocio.direccion.trim() !== "" && (
            <p className="direccion">
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
                <path
                  fill="currentColor"
                  d="M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7Zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5Z"
                />
              </svg>
              <span>{negocio.direccion}</span>
            </p>
          )}
          {visibles.length > 0 && (
            <p className="atienden">
              <span className="atienden-rotulo">Atienden: </span>
              {visibles.join(", ")}
              {resto > 0 && ` y ${resto} más`}
            </p>
          )}
        </div>
      </div>
    </header>
  );
}

function Logo({ logo, nombre }: { logo: string | null; nombre: string }) {
  const [fallo, setFallo] = useState(false);
  if (logo === null || fallo) {
    return (
      <span className="logo logo-inicial" aria-hidden="true">
        {inicialDe(nombre)}
      </span>
    );
  }
  return (
    <span className="logo">
      <img src={logo} alt={`Logo de ${nombre}`} width={72} height={72} onError={() => setFallo(true)} />
    </span>
  );
}
