import { useParams } from "react-router-dom";
import { ConsultaDeNegocio } from "../compartido/negocio/ConsultaDeNegocio";
import { ConTemaDelNegocio } from "../compartido/negocio/ConTemaDelNegocio";
import { clasificarSlug } from "../slugs/reservados";
import { NoEncontrada } from "./NoEncontrada";
import { PanelDeMisDatos } from "./misDatos/PanelDeMisDatos";

const rutaDeMisDatos = (slug: string) => `/${slug}/mis-datos`;
const tituloDeMisDatos = (negocio: { nombre: string }) => `Mis datos — ${negocio.nombre}`;

/** Ruta `/<slug>/mis-datos`: ver y borrar los datos propios en ese negocio. */
export function MisDatos() {
  const { slug = "" } = useParams();
  if (clasificarSlug(slug) !== "negocio") return <NoEncontrada />;
  return (
    <ConsultaDeNegocio slug={slug} rutaDe={rutaDeMisDatos} tituloDeLaPagina={tituloDeMisDatos}>
      {(negocio) => (
        <ConTemaDelNegocio negocio={negocio}>
          <PanelDeMisDatos negocio={negocio} />
        </ConTemaDelNegocio>
      )}
    </ConsultaDeNegocio>
  );
}
