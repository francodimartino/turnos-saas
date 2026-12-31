import { useEffect, type ReactNode } from "react";
import { temaDelNegocio, variablesDelTema } from "./colores";
import { Navigate } from "react-router-dom";
import type { Negocio } from "../../api/negocios";
import { Marco, type PaginaDeCliente } from "../Marco";
import { PaginaDeAviso } from "../PaginaDeAviso";
import { NoDisponible } from "../NoDisponible";
import { useNegocio } from "./useNegocio";

interface Props {
  slug: string;
  /** Ruta de la pantalla para un slug (un slug anterior lleva a esta misma pantalla con el vigente). */
  rutaDe: (slug: string) => string;
  tituloDeLaPagina: (negocio: Negocio) => string;
  children: (negocio: Negocio) => ReactNode;
  /** La página tiene su propio fondo y pie (la reserva); sin esto, papel con el color del negocio en los acentos. */
  pagina?: (negocio: Negocio) => PaginaDeCliente;
}

/**
 * Carga el negocio de `slug` y muestra "cargando", "no disponible", el error con reintentar o, con el negocio listo, el
 * contenido. Un slug anterior ya viene resuelto por el backend: la barra de direcciones pasa a la dirección vigente.
 */
export function ConsultaDeNegocio({ slug, rutaDe, tituloDeLaPagina, children, pagina }: Props) {
  const { estado, reintentar } = useNegocio(slug);

  useEffect(() => {
    document.title = estado.tipo === "listo" ? tituloDeLaPagina(estado.negocio) : "Agendemos";
  }, [estado, tituloDeLaPagina]);

  switch (estado.tipo) {
    case "cargando":
      return (
        <Marco>
          <div role="status" aria-busy="true" className="negocio-cargando">
            <span className="solo-lectores">Cargando…</span>
            <div className="esqueleto esqueleto-encabezado" aria-hidden="true" />
            <div className="esqueleto esqueleto-opcion" aria-hidden="true" />
            <div className="esqueleto esqueleto-opcion" aria-hidden="true" />
          </div>
        </Marco>
      );
    case "no_disponible":
      return <NoDisponible />;
    case "error":
      return (
        <PaginaDeAviso
          titulo="No pudimos cargar la página"
          accion={
            <button type="button" className="boton" onClick={reintentar}>
              Reintentar
            </button>
          }
        >
          <p role="alert">
            {estado.sinConexion
              ? "No hay conexión con el servidor. Revisá tu internet e intentá de nuevo."
              : "Algo salió mal de nuestro lado. Probá de nuevo en unos instantes."}
          </p>
        </PaginaDeAviso>
      );
    case "listo":
      if (estado.negocio.slug !== slug) return <Navigate to={rutaDe(estado.negocio.slug)} replace />;
      return (
        <Marco cliente={pagina?.(estado.negocio) ?? { estilo: variablesDelTema(temaDelNegocio(estado.negocio.color_principal)) }}>
          {children(estado.negocio)}
        </Marco>
      );
  }
}
