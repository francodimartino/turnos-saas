import { useEffect, useState, type ReactNode } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import type { Negocio } from "../../../api/negocios";
import { ConsultaDeNegocio } from "../../../compartido/negocio/ConsultaDeNegocio";
import { clasificarSlug } from "../../../slugs/reservados";
import { NoEncontrada } from "../../NoEncontrada";
import { paginaDeNegocio } from "../paginaDeNegocio";

/**
 * La puntuación que una app de mensajes puede pegar al final del enlace ("…{link}."), tal cual o codificada. Un token usa
 * solo letras, números, "-" y "_": nada de esto puede ser parte de él.
 */
const PUNTUACION_FINAL = /(?:[.,;:!?)\]}>'"…»”’]|%22|%3E|%C2%BB|%E2%80%A6|%E2%80%9D|%E2%80%99)+$/i;

const paginaDelEnlace = (negocio: Negocio) => paginaDeNegocio(negocio, "pagina-enlace");

interface Props {
  /** Ruta de la pantalla para un slug. */
  rutaDe: (slug: string) => string;
  titulo: (negocio: { nombre: string }) => string;
  children: (negocio: Negocio, token: string) => ReactNode;
}

/**
 * Una pantalla a la que se llega con un enlace privado (`…#<token>`).
 *
 * El token llega en el fragmento, que el navegador no manda a ningún servidor ni en el `Referer`. Apenas se lee, se saca
 * de la barra de direcciones y queda en el estado de esta entrada del historial (nunca en el almacenamiento del
 * navegador): así recargar o volver atrás siguen mostrando lo mismo, y copiar la dirección no lo comparte. Abrir la
 * dirección sin el fragmento en otra pestaña es un enlace que no funciona.
 */
export function RutaDeEnlace({ rutaDe, titulo, children }: Props) {
  const { slug = "" } = useParams();
  const ubicacion = useLocation();
  const navegar = useNavigate();
  const enLaDireccion = ubicacion.hash.slice(1).replace(PUNTUACION_FINAL, "");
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
    <ConsultaDeNegocio slug={slug} rutaDe={rutaDe} tituloDeLaPagina={titulo} pagina={paginaDelEnlace}>
      {(negocio) => children(negocio, token)}
    </ConsultaDeNegocio>
  );
}
