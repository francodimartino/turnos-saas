import type { ReactNode } from "react";
import "./tabla.css";

export interface Fila {
  id: string;
  /** Una celda por columna, en el mismo orden. */
  celdas: readonly ReactNode[];
}

/**
 * Tabla de datos: cuando no entra, cada fila pasa a ser una tarjeta (`tabla.css`). Los `role` explícitos la mantienen
 * como tabla para los lectores de pantalla en esa forma.
 */
export function Tabla({ columnas, filas }: { columnas: readonly string[]; filas: readonly Fila[] }) {
  return (
    <div className="tabla-marco">
      <table className="tabla-datos" role="table">
        <thead role="rowgroup">
          <tr role="row">
            {columnas.map((c) => (
              <th key={c} role="columnheader">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup">
          {filas.map((f) => (
            <tr key={f.id} role="row">
              {f.celdas.map((celda, i) => (
                <td key={columnas[i]} role="cell" data-columna={columnas[i]}>
                  <div>{celda}</div>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
