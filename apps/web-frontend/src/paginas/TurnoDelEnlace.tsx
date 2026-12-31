import { PanelDelEnlace } from "./negocio/enlace/PanelDelEnlace";
import { RutaDeEnlace } from "./negocio/enlace/RutaDeEnlace";

const rutaDelTurno = (slug: string) => `/${slug}/turno`;
const tituloDelTurno = (negocio: { nombre: string }) => `Tu turno — ${negocio.nombre}`;

/** Ruta `/<slug>/turno#<token>`: el enlace privado de un turno. */
export function TurnoDelEnlace() {
  return (
    <RutaDeEnlace rutaDe={rutaDelTurno} titulo={tituloDelTurno}>
      {(negocio, token) => <PanelDelEnlace key={`${negocio.slug}#${token}`} negocio={negocio} token={token} />}
    </RutaDeEnlace>
  );
}
