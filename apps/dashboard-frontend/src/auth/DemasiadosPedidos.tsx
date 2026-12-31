import { useEffect, useState } from "react";
import { Entrada } from "../compartido/Entrada";
import { Boton } from "../compartido/ui/Boton";
import { useSesion, type EstadoSesion } from "./SesionContext";

type Limitada = Extract<EstadoSesion, { estado: "limitada" }>;

/** El servidor frenó los pedidos al cargar la sesión: no es lo mismo que no haber ingresado, así que no se va al login. */
export function DemasiadosPedidos({ limite }: { limite: Limitada }) {
  const { recargar } = useSesion();
  const [ahora, setAhora] = useState(() => Date.now());
  const [reintentando, setReintentando] = useState(false);
  const { hasta, esperaSeg } = limite;

  useEffect(() => {
    const reloj = setInterval(() => {
      setAhora(Date.now());
      if (Date.now() >= hasta) clearInterval(reloj);
    }, 500);
    return () => clearInterval(reloj);
  }, [hasta]);

  const restan = Math.max(0, Math.min(esperaSeg, Math.ceil((hasta - ahora) / 1000)));
  const bloqueado = restan > 0 || reintentando;

  function reintentar() {
    if (bloqueado) return;
    setReintentando(true);
    void recargar().finally(() => setReintentando(false));
  }

  let texto = "Reintentar";
  if (reintentando) texto = "Reintentando…";
  else if (restan > 0) texto = `Reintentar en ${restan} s`;

  return (
    <Entrada titulo="Esperá un momento">
      <p role="alert">Hubo demasiados pedidos seguidos. Esperá un momento y volvé a probar.</p>
      {/* `aria-disabled` en lugar de `disabled`: el botón no pierde el foco mientras se espera. */}
      <Boton aria-disabled={bloqueado} onClick={reintentar}>
        {texto}
      </Boton>
    </Entrada>
  );
}
