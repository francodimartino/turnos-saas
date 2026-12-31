import type { Ref } from "react";
import type { Franja, PedidoDeEspera } from "../../../../api/espera";
import { fechaLarga } from "../../../../compartido/horarios/fechas";
import { Cargando } from "./Cargando";

export const FRANJAS: readonly (readonly [Franja, string])[] = [
  ["manana", "Mañana"],
  ["tarde", "Tarde"],
  ["cualquiera", "Cualquiera"],
];

interface Props {
  /** `null` mientras no llegó la primera respuesta. */
  pedidos: readonly PedidoDeEspera[] | null;
  fallo: boolean;
  /** El pedido que se está dando de baja. */
  borrando: string | null;
  deshabilitado: boolean;
  /** Resultado de la última baja. */
  resultado: { tipo: "hecho" | "error"; mensaje: string } | null;
  tituloRef: Ref<HTMLHeadingElement>;
  onReintentar: () => void;
  onDarDeBaja: (pedido: PedidoDeEspera) => void;
}

/** Los pedidos activos propios, cada uno con su baja. */
export function PedidosDeEspera({ pedidos, fallo, borrando, deshabilitado, resultado, tituloRef, onReintentar, onDarDeBaja }: Props) {
  return (
    <section className="espera-pedidos" aria-labelledby="espera-pedidos-titulo">
      <h3 id="espera-pedidos-titulo" ref={tituloRef} tabIndex={-1}>
        Tus pedidos en la lista
      </h3>
      {resultado !== null && (
        <p role={resultado.tipo === "error" ? "alert" : "status"} className={resultado.tipo === "error" ? "mensaje-error" : "reserva-texto"}>
          {resultado.mensaje}
        </p>
      )}
      {pedidos === null && !fallo && <Cargando texto="Cargando tus pedidos…" bloques={["fila", "fila"]} />}
      {fallo && (
        <>
          <p role="alert" className="mensaje-error">
            {pedidos === null ? "No pudimos cargar tus pedidos." : "No pudimos actualizar tus pedidos."}
          </p>
          <button type="button" className="reserva-enlace" onClick={onReintentar}>
            Reintentar
          </button>
        </>
      )}
      {pedidos !== null && pedidos.length === 0 && <p className="reserva-texto">No tenés pedidos en la lista de espera.</p>}
      {pedidos !== null && pedidos.length > 0 && (
        <ul>
          {pedidos.map((p) => {
            const franja = FRANJAS.find(([valor]) => valor === p.franja)?.[1] ?? p.franja;
            const cuando = `${fechaLarga(p.dia)} · ${franja}`;
            return (
              <li key={p.id}>
                <span>
                  <strong>{cuando}</strong>
                  <span>
                    {p.servicio} con {p.profesional ?? "cualquiera"}
                  </span>
                </span>
                <button
                  type="button"
                  className="reserva-enlace"
                  disabled={deshabilitado}
                  aria-label={borrando === p.id ? undefined : `Dar de baja el pedido del ${cuando}, ${p.servicio}`}
                  onClick={() => onDarDeBaja(p)}
                >
                  {borrando === p.id ? "Dando de baja…" : "Dar de baja"}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
