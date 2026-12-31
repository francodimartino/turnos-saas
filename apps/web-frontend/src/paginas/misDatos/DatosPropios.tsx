import { Link } from "react-router-dom";
import type { MisDatos } from "../../api/datos";
import { fechaConAnio, horaEnZona, instanteDe } from "../../compartido/horarios/fechas";
import { nombreDeCanal } from "./mensajes";

/** La política aceptada, en una línea con su enlace. */
function PoliticaAceptada({ politica, zona }: { politica: MisDatos["politica"]; zona: string }) {
  if (politica === null) return <p className="datos-politica">No hay una política aceptada.</p>;
  const instante = instanteDe(politica.aceptada_at);
  const cuando = instante === null ? "" : ` el ${fechaConAnio(instante, zona)} a las ${horaEnZona(instante, zona)}`;
  return (
    <p className="datos-politica">
      Aceptaste la <Link to="/privacidad">política de privacidad</Link> (versión {politica.version}){cuando}.
    </p>
  );
}

/**
 * Lo demás que el negocio guarda de la persona (lo editable está en el formulario). Solo se dibuja: nada de esto se
 * guarda en el navegador.
 */
export function DatosPropios({ datos, zona }: { datos: MisDatos; zona: string }) {
  return (
    <>
      <h3 id="mis-datos-canales">Canales de contacto</h3>
      {datos.canales.length === 0 ? (
        <p>No tenés canales de contacto cargados.</p>
      ) : (
        <ul className="datos-propios" aria-labelledby="mis-datos-canales">
          {datos.canales.map((c) => (
            <li key={`${c.canal}-${c.identificador}`}>
              <strong>{nombreDeCanal(c.canal)}</strong>
              <span className="datos-canal-id">{c.identificador}</span>
              <span className="datos-canal-estado">{c.verificado ? "Verificado" : "Sin verificar"}</span>
            </li>
          ))}
        </ul>
      )}
      <PoliticaAceptada politica={datos.politica} zona={zona} />
    </>
  );
}
