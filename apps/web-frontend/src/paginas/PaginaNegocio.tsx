import { useParams } from "react-router-dom";
import { ConsultaDeNegocio } from "../compartido/negocio/ConsultaDeNegocio";
import { clasificarSlug } from "../slugs/reservados";
import { NoEncontrada } from "./NoEncontrada";
import { PasosDeReserva } from "./negocio/PasosDeReserva";
import { ConTemaDelNegocio } from "../compartido/negocio/ConTemaDelNegocio";
import "./negocio/negocio.css";

const rutaDelNegocio = (slug: string) => `/${slug}`;
const tituloDelNegocio = (negocio: { nombre: string }) => `${negocio.nombre} — Agendemos`;

/** Ruta `/<slug>`: un nombre reservado o con formato inválido nunca se trata como negocio ni se consulta al backend. */
export function PaginaNegocio() {
  const { slug = "" } = useParams();
  if (clasificarSlug(slug) !== "negocio") return <NoEncontrada />;
  return (
    <ConsultaDeNegocio slug={slug} rutaDe={rutaDelNegocio} tituloDeLaPagina={tituloDelNegocio}>
      {(negocio) => (
        <ConTemaDelNegocio negocio={negocio}>
          <PasosDeReserva negocio={negocio} />
        </ConTemaDelNegocio>
      )}
    </ConsultaDeNegocio>
  );
}
