import { useEffect, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { ConsultaDeNegocio } from "../compartido/negocio/ConsultaDeNegocio";
import { clasificarSlug } from "../slugs/reservados";
import { vieneDeBorrarLosDatos } from "./avisoDeBorrado";
import { NoEncontrada } from "./NoEncontrada";
import { PasosDeReserva } from "./negocio/PasosDeReserva";
import { DenunciarNegocio } from "./negocio/reporte/DenunciarNegocio";
import { ConTemaDelNegocio } from "../compartido/negocio/ConTemaDelNegocio";
import "./negocio/negocio.css";

const rutaDelNegocio = (slug: string) => `/${slug}`;
const tituloDelNegocio = (negocio: { nombre: string }) => `${negocio.nombre} — Agendemos`;

/** Ruta `/<slug>`: un nombre reservado o con formato inválido nunca se trata como negocio ni se consulta al backend. */
export function PaginaNegocio() {
  const { slug = "" } = useParams();
  const ubicacion = useLocation();
  const navegar = useNavigate();
  // Al volver de borrar los datos, la página lo avisa una vez; la dirección y el historial quedan limpios.
  const [datosBorrados] = useState(() => vieneDeBorrarLosDatos(ubicacion.state));
  useEffect(() => {
    if (datosBorrados) navegar(ubicacion.pathname, { replace: true, state: null });
  }, [datosBorrados, navegar, ubicacion.pathname]);
  if (clasificarSlug(slug) !== "negocio") return <NoEncontrada />;
  return (
    <ConsultaDeNegocio slug={slug} rutaDe={rutaDelNegocio} tituloDeLaPagina={tituloDelNegocio}>
      {(negocio) => (
        <ConTemaDelNegocio negocio={negocio}>
          {datosBorrados && (
            <p role="status" className="aviso-resultado">
              <strong>Borramos tus datos y cerramos tu sesión.</strong> Para reservar de nuevo vas a tener que ingresar tus datos otra vez.
            </p>
          )}
          <PasosDeReserva negocio={negocio} />
          <DenunciarNegocio slug={negocio.slug} />
        </ConTemaDelNegocio>
      )}
    </ConsultaDeNegocio>
  );
}
