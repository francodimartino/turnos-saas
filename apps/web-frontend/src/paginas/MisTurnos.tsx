import { useParams } from "react-router-dom";
import { ConsultaDeNegocio } from "../compartido/negocio/ConsultaDeNegocio";
import { ConTemaDelNegocio } from "../compartido/negocio/ConTemaDelNegocio";
import { clasificarSlug } from "../slugs/reservados";
import { NoEncontrada } from "./NoEncontrada";
import { PanelDeMisTurnos } from "./misTurnos/PanelDeMisTurnos";

const rutaDeMisTurnos = (slug: string) => `/${slug}/mis-turnos`;
const tituloDeMisTurnos = (negocio: { nombre: string }) => `Mis turnos — ${negocio.nombre}`;

/** Ruta `/<slug>/mis-turnos`: los turnos de la persona en ese negocio (con sesión) o el ingreso por código. */
export function MisTurnos() {
  const { slug = "" } = useParams();
  if (clasificarSlug(slug) !== "negocio") return <NoEncontrada />;
  return (
    <ConsultaDeNegocio slug={slug} rutaDe={rutaDeMisTurnos} tituloDeLaPagina={tituloDeMisTurnos}>
      {(negocio) => (
        <ConTemaDelNegocio negocio={negocio}>
          <PanelDeMisTurnos negocio={negocio} />
        </ConTemaDelNegocio>
      )}
    </ConsultaDeNegocio>
  );
}
