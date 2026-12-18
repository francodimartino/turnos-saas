import type { MisDatos } from "../../api/datos";
import { describirInstante, instanteDe } from "../../compartido/horarios/fechas";
import { nombreDeCanal } from "./mensajes";

const NO_CARGADO = "No cargado";

function Dato({ etiqueta, valor }: { etiqueta: string; valor: string | null }) {
  return (
    <li>
      <strong>{etiqueta}</strong>
      <span>{valor === null || valor === "" ? NO_CARGADO : valor}</span>
    </li>
  );
}

function textoDeLaPolitica(politica: MisDatos["politica"], zona: string): string {
  if (politica === null) return "No hay una política aceptada";
  const instante = instanteDe(politica.aceptada_at);
  const cuando = instante === null ? "" : `, el ${describirInstante(instante, zona)}`;
  return `versión ${politica.version}${cuando}`;
}

/** Lo que el negocio guarda de la persona. Solo se dibuja: nada de esto se guarda en el navegador. */
export function DatosPropios({ datos, zona }: { datos: MisDatos; zona: string }) {
  return (
    <>
      <ul className="datos-propios" aria-label="Tus datos">
        <Dato etiqueta="Nombre" valor={datos.nombre} />
        <Dato etiqueta="Teléfono" valor={datos.telefono} />
        <Dato etiqueta="Email" valor={datos.email} />
        <li>
          <strong>Política de privacidad aceptada</strong>
          <span>{textoDeLaPolitica(datos.politica, zona)}</span>
        </li>
      </ul>
      <h3 id="mis-datos-canales">Canales de contacto</h3>
      {datos.canales.length === 0 ? (
        <p>No tenés canales de contacto cargados.</p>
      ) : (
        <ul className="datos-propios" aria-labelledby="mis-datos-canales">
          {datos.canales.map((c) => (
            <li key={`${c.canal}-${c.identificador}`}>
              <strong>{nombreDeCanal(c.canal)}</strong>
              <span>{c.identificador}</span>
              <span className="datos-canal-estado">{c.verificado ? "verificado" : "sin verificar"}</span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
