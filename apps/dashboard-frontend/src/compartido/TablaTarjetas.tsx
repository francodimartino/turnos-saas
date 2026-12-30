import type { Key, ReactNode } from "react";
import "./panelDeGestion.css";

interface Fila {
  clave: Key;
  /** Una celda por columna, en el mismo orden. */
  celdas: readonly ReactNode[];
}

interface Props {
  columnas: readonly string[];
  filas: readonly Fila[];
  /** La última columna son botones: en la tarjeta van abajo, sin rótulo. */
  conAcciones?: boolean;
}

/**
 * Tabla que, cuando no entra, pasa a una tarjeta por fila: cada dato lleva el nombre de su columna y la primera celda
 * hace de título. Los roles se declaran porque el CSS de la vista en tarjetas le saca el `display` a la tabla.
 */
export function TablaTarjetas({ columnas, filas, conAcciones = false }: Props) {
  return (
    <div className="gestion-tabla">
      <table role="table">
        <thead role="rowgroup">
          <tr role="row">
            {columnas.map((columna) => (
              <th key={columna} role="columnheader">
                {columna}
              </th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup">
          {filas.map((fila) => (
            <tr key={fila.clave} role="row">
              {fila.celdas.map((celda, i) => {
                const esAcciones = conAcciones && i === columnas.length - 1;
                return (
                  <td
                    key={columnas[i]}
                    role="cell"
                    className={esAcciones ? "gestion-celda-acciones" : undefined}
                    data-columna={i === 0 || esAcciones ? undefined : columnas[i]}
                  >
                    <div className={esAcciones ? "gestion-acciones" : "gestion-dato"}>{celda}</div>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
