import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import type { Negocio } from "../api/negocios";
import { ConsultaDeNegocio } from "../compartido/negocio/ConsultaDeNegocio";
import { EncabezadoNegocio } from "../compartido/negocio/EncabezadoNegocio";
import { clases } from "../compartido/ui/clases";
import { temaNegocio, variablesDeNegocio } from "./negocio/reserva/talon/temaNegocio";
import { clasificarSlug } from "../slugs/reservados";
import { vieneDeBorrarLosDatos } from "./avisoDeBorrado";
import { NoEncontrada } from "./NoEncontrada";
import { DenunciarNegocio } from "./negocio/reporte/DenunciarNegocio";
import { Reserva } from "./negocio/Reserva";
import "../compartido/negocio/negocio.css";

const rutaDelNegocio = (slug: string) => `/${slug}`;
const tituloDelNegocio = (negocio: { nombre: string }) => `${negocio.nombre} — Agendemos`;

/** La página de reservas: fondo del color del negocio y "Reportar este negocio" al pie. */
function paginaDeReserva(negocio: Negocio) {
  const tema = temaNegocio(negocio.color_principal);
  return {
    clase: clases("pagina-reserva", tema.contorno && "con-contorno"),
    estilo: variablesDeNegocio(tema),
    pieExtra: <DenunciarNegocio key={negocio.slug} slug={negocio.slug} />,
  };
}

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
    <ConsultaDeNegocio slug={slug} rutaDe={rutaDelNegocio} tituloDeLaPagina={tituloDelNegocio} pagina={paginaDeReserva}>
      {(negocio) => (
        <div className="pagina-negocio">
          <EncabezadoNegocio
            negocio={negocio}
            derecha={
              <Link to={`/${negocio.slug}/mis-turnos`} className="ui-enlace-suelto">
                Mis turnos
              </Link>
            }
          />
          {datosBorrados && (
            <p role="status" className="aviso-resultado">
              <strong>Borramos tus datos y cerramos tu sesión.</strong> Para reservar de nuevo vas a tener que ingresar tus datos otra vez.
            </p>
          )}
          <Reserva key={negocio.slug} negocio={negocio} />
        </div>
      )}
    </ConsultaDeNegocio>
  );
}
