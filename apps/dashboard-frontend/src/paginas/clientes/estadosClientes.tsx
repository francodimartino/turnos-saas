import { useEffect, useState } from "react";
import { ErrorApi } from "../../api/cliente";

/** Demora antes de dibujar los bloques de carga: una respuesta rápida no llega a parpadear. */
export const DEMORA_ESQUELETO_MS = 300;

export const MENSAJE_NO_SE_GUARDO = "No se guardó. Probá de nuevo.";

/** Bloques con la forma de lo que se está cargando, sin giradores. */
export function Esqueleto({ que, filas = 3 }: { que: string; filas?: number }) {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const espera = setTimeout(() => setVisible(true), DEMORA_ESQUELETO_MS);
    return () => clearTimeout(espera);
  }, []);
  return (
    <div className="clientes-esqueleto" role="status" aria-busy="true">
      <span className="ui-solo-lectores">Cargando {que}…</span>
      {visible &&
        Array.from({ length: filas }, (_, i) => <span key={i} className="clientes-bloque" aria-hidden="true" />)}
    </div>
  );
}

export function FalloDeCarga({ mensaje, reintentar }: { mensaje: string; reintentar: () => void }) {
  return (
    <div className="clientes-fallo">
      <p className="clientes-fallo-titulo">Algo se trabó.</p>
      <p role="alert">{mensaje}</p>
      <button type="button" className="clientes-contorno" onClick={reintentar}>
        Reintentar
      </button>
    </div>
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

/** ¿No se sabe si el cambio llegó a guardarse (sin conexión o falla del servidor)? */
export function fallaAlGuardar(e: unknown): boolean {
  return !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500;
}
