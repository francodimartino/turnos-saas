import { useEffect, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import type { Negocio } from "../api/negocios";
import { ConsultaDeNegocio } from "../compartido/negocio/ConsultaDeNegocio";
import { clasificarSlug } from "../slugs/reservados";
import { NoEncontrada } from "./NoEncontrada";
import { PanelDelEnlace } from "./negocio/enlace/PanelDelEnlace";
import { paginaDeNegocio } from "./negocio/paginaDeNegocio";

const rutaDelTurno = (slug: string) => `/${slug}/turno`;
const tituloDelTurno = (negocio: { nombre: string }) => `Tu turno — ${negocio.nombre}`;
const paginaDelTurno = (negocio: Negocio) => paginaDeNegocio(negocio, "pagina-enlace");

/**
 * Ruta `/<slug>/turno#<token>`: el enlace privado de un turno.
 *
 * El token llega en el fragmento, que el navegador no manda a ningún servidor ni en el `Referer`. Apenas se lee, se saca
 * de la barra de direcciones y queda en el estado de esta entrada del historial (nunca en el almacenamiento del
 * navegador): así recargar o volver atrás siguen mostrando el turno, y copiar la dirección no lo comparte. Abrir la
 * dirección sin el fragmento en otra pestaña es un enlace que no funciona.
 */
export function TurnoDelEnlace() {
  const { slug = "" } = useParams();
  const ubicacion = useLocation();
  const navegar = useNavigate();
  const enLaDireccion = ubicacion.hash.slice(1);
  const enElHistorial = (ubicacion.state as { enlace?: unknown } | null)?.enlace;
  const guardado = typeof enElHistorial === "string" ? enElHistorial : "";
  const [token, setToken] = useState(enLaDireccion || guardado);
  // Otro enlace abierto en la misma pestaña.
  if (enLaDireccion !== "" && enLaDireccion !== token) setToken(enLaDireccion);

  useEffect(() => {
    if (token !== "" && (ubicacion.hash !== "" || ubicacion.search !== "" || guardado !== token)) {
      navegar({ pathname: ubicacion.pathname }, { replace: true, state: { enlace: token } });
    }
  }, [token, guardado, ubicacion.pathname, ubicacion.hash, ubicacion.search, navegar]);

  if (clasificarSlug(slug) !== "negocio") return <NoEncontrada />;
  return (
    <ConsultaDeNegocio slug={slug} rutaDe={rutaDelTurno} tituloDeLaPagina={tituloDelTurno} pagina={paginaDelTurno}>
      {(negocio) => <PanelDelEnlace key={`${negocio.slug}#${token}`} negocio={negocio} token={token} />}
    </ConsultaDeNegocio>
  );
}
