import { useSesion } from "./SesionContext";

/** Sesión válida de una cuenta que no puede trabajar en ningún negocio. */
export function SinAcceso() {
  const { salir } = useSesion();
  return (
    <main className="tarjeta">
      <h1>Sin acceso</h1>
      <p>Tu cuenta no tiene acceso a ningún negocio. Si te tenían que sumar, pedí que te inviten de nuevo.</p>
      <button type="button" onClick={() => void salir()}>
        Cerrar sesión
      </button>
    </main>
  );
}
