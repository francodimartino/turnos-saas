import { useEffect, useState } from "react";

/** La hora actual, refrescada cada tanto: lo que cambia con el reloj (empezó, venció, línea de ahora) se redibuja. */
export function useAhora(cadaMs = 30_000): number {
  const [ahora, setAhora] = useState(() => Date.now());
  useEffect(() => {
    const reloj = window.setInterval(() => setAhora(Date.now()), cadaMs);
    return () => window.clearInterval(reloj);
  }, [cadaMs]);
  return ahora;
}
