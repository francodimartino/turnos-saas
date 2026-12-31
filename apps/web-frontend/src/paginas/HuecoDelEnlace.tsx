import { PanelDelHueco } from "./negocio/enlace/PanelDelHueco";
import { RutaDeEnlace } from "./negocio/enlace/RutaDeEnlace";

const rutaDelHueco = (slug: string) => `/${slug}/hueco`;
const tituloDelHueco = (negocio: { nombre: string }) => `Se liberó un turno — ${negocio.nombre}`;

/** Ruta `/<slug>/hueco#<token>`: el enlace del aviso de que se liberó un horario. */
export function HuecoDelEnlace() {
  return (
    <RutaDeEnlace rutaDe={rutaDelHueco} titulo={tituloDelHueco}>
      {(negocio, token) => <PanelDelHueco key={`${negocio.slug}#${token}`} negocio={negocio} token={token} />}
    </RutaDeEnlace>
  );
}
