import { useState } from "react";
import { Entrada } from "../compartido/Entrada";
import { Boton } from "../compartido/ui/Boton";
import { useSesion } from "./SesionContext";

/** El panel no llegó al servidor al cargar la sesión: no se sabe quién es, así que no se va al login. */
export function SinConexion() {
  const { recargar } = useSesion();
  const [reintentando, setReintentando] = useState(false);

  function reintentar() {
    if (reintentando) return;
    setReintentando(true);
    void recargar().finally(() => setReintentando(false));
  }

  return (
    <Entrada titulo="Algo se trabó.">
      <p role="alert">Sin conexión. Revisá internet y probá de nuevo.</p>
      {/* `aria-disabled` en lugar de `disabled`: el botón no pierde el foco mientras se reintenta. */}
      <Boton aria-disabled={reintentando} onClick={reintentar}>
        {reintentando ? "Reintentando…" : "Reintentar"}
      </Boton>
    </Entrada>
  );
}
