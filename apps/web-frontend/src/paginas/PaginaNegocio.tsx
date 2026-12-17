import { useEffect, useMemo } from "react";
import { Navigate, useParams } from "react-router-dom";
import type { Negocio } from "../api/negocios";
import { Marco } from "../compartido/Marco";
import { PaginaDeAviso } from "../compartido/PaginaDeAviso";
import { clasificarSlug } from "../slugs/reservados";
import { NoDisponible } from "./NoDisponible";
import { NoEncontrada } from "./NoEncontrada";
import { EncabezadoNegocio } from "./negocio/EncabezadoNegocio";
import { PasosDeReserva } from "./negocio/PasosDeReserva";
import { temaDelNegocio, variablesDelTema } from "./negocio/colores";
import { useNegocio } from "./useNegocio";
import "./negocio/negocio.css";

/** Ruta `/<slug>`: un nombre reservado o con formato inválido nunca se trata como negocio ni se consulta al backend. */
export function PaginaNegocio() {
  const { slug = "" } = useParams();
  return clasificarSlug(slug) === "negocio" ? <ConsultaDeNegocio slug={slug} /> : <NoEncontrada />;
}

function ConsultaDeNegocio({ slug }: { slug: string }) {
  const { estado, reintentar } = useNegocio(slug);

  useEffect(() => {
    document.title = estado.tipo === "listo" ? `${estado.negocio.nombre} — Agendemos` : "Agendemos";
  }, [estado]);

  switch (estado.tipo) {
    case "cargando":
      return (
        <Marco>
          <div role="status" className="negocio-cargando">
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
      // Un slug anterior: el backend ya contestó con el negocio vigente y la barra de direcciones pasa a la vigente.
      if (estado.negocio.slug !== slug) return <Navigate to={`/${estado.negocio.slug}`} replace />;
      return (
        <Marco>
          <ContenidoDelNegocio negocio={estado.negocio} />
        </Marco>
      );
  }
}

/** Página del negocio con sus colores: los valida y los aplica como variables de estilo. */
function ContenidoDelNegocio({ negocio }: { negocio: Negocio }) {
  const tema = useMemo(() => temaDelNegocio(negocio.color_principal, negocio.color_secundario), [negocio.color_principal, negocio.color_secundario]);
  return (
    <div className="pagina-negocio" style={variablesDelTema(tema)}>
      <EncabezadoNegocio negocio={negocio} />
      <PasosDeReserva negocio={negocio} />
    </div>
  );
}
