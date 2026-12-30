import { useEffect, useState } from "react";
import { Boton } from "../../compartido/ui/Boton";

/** Cargando: bloques con la forma de la grilla, sin giradores, que recién aparecen a los 300 ms. */
export function EsqueletoAgenda() {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const espera = window.setTimeout(() => setVisible(true), 300);
    return () => window.clearTimeout(espera);
  }, []);
  return (
    <div className="agenda-esqueleto" role="status" aria-busy="true">
      <span className="ui-solo-lectores">Cargando…</span>
      {visible && [0, 1, 2].map((i) => <span key={i} className="agenda-esqueleto-columna" aria-hidden="true" />)}
    </div>
  );
}

export function ErrorDeAgenda({ alReintentar }: { alReintentar: () => void }) {
  return (
    <div className="ui-estado ui-estado-error">
      <div role="alert">
        <p className="ui-estado-titulo">Algo se trabó.</p>
        <p>No pudimos cargar la agenda. Tus turnos siguen guardados.</p>
      </div>
      <Boton variante="contorno" onClick={alReintentar}>
        Reintentar
      </Boton>
    </div>
  );
}
