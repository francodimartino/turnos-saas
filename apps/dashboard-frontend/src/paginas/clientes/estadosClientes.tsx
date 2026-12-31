import { ErrorApi } from "../../api/cliente";
import { AlgoSeTrabo, Esqueleto as Cargando } from "../../compartido/ui/Estados";

export { DEMORA_ESQUELETO_MS } from "../../compartido/ui/Estados";

/** Bloques con la forma de lo que se está cargando. */
export function Esqueleto({ que, filas = 3 }: { que: string; filas?: number }) {
  return (
    <Cargando className="clientes-esqueleto" etiqueta={`Cargando ${que}…`}>
      {Array.from({ length: filas }, (_, i) => <span key={i} className="clientes-bloque" aria-hidden="true" />)}
    </Cargando>
  );
}

export function FalloDeCarga({ mensaje, reintentar }: { mensaje: string; reintentar: () => void }) {
  return (
    <AlgoSeTrabo
      className="clientes-fallo"
      claseTitulo="clientes-fallo-titulo"
      alerta="mensaje"
      mensaje={mensaje}
      accion={
        <button type="button" className="clientes-contorno" onClick={reintentar}>
          Reintentar
        </button>
      }
    />
  );
}

/** El texto de un fallo de lectura, según lo que respondió la API. Nunca repite un texto interno del servidor. */
export function errorDeCarga(e: unknown, que: string): ErrorApi {
  const estado = e instanceof ErrorApi ? e.estado : 0;
  const codigo = e instanceof ErrorApi ? e.codigo : "sin_conexion";
  let mensaje = `No pudimos cargar ${que}. Tus turnos siguen guardados.`;
  if (estado === 403) mensaje = "Esta parte la maneja quien administra el negocio.";
  else if (estado === 404) mensaje = "Acá no hay nada.";
  // El tope de pedidos dice cuánto esperar: ese texto sirve tal cual.
  else if (estado === 429 && e instanceof ErrorApi) mensaje = e.message;
  return new ErrorApi(estado, codigo, mensaje);
}
