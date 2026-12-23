import { useSesion } from "../../auth/SesionContext";
import { FormularioContrasena } from "./FormularioContrasena";

/** Datos de la propia cuenta, para cualquier persona con sesión en el panel. */
export function PaginaCuenta() {
  const { estado } = useSesion();
  if (estado.estado !== "activa") return null;
  return (
    <section>
      <h1>Mi cuenta</h1>
      <h2>Cambiar contraseña</h2>
      <p>
        {estado.sesion.isOwner || estado.sesion.aal === "aal2"
          ? "Para cambiarla te vamos a pedir, además de tu contraseña actual, un código de tu app autenticadora."
          : "Para cambiarla confirmá tu contraseña actual."}{" "}
        Al cambiarla, cerramos tus sesiones en los otros dispositivos.
      </p>
      <FormularioContrasena />
    </section>
  );
}
