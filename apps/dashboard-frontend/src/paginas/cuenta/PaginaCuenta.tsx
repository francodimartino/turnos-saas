import { useSesion } from "../../auth/SesionContext";
import { InvitacionesPendientes } from "../../compartido/InvitacionesPendientes";
import { VolverAHoy } from "../../compartido/VolverAHoy";
import { FormularioContrasena } from "./FormularioContrasena";
import { FormularioEmail } from "./FormularioEmail";
import "../../compartido/ajustes.css";

/** Datos de la propia cuenta, para cualquier persona con sesión en el panel. */
export function PaginaCuenta() {
  const { estado } = useSesion();
  if (estado.estado !== "activa") return null;
  return (
    <section className="ajustes">
      <VolverAHoy />
      <h1>Mi cuenta</h1>
      <InvitacionesPendientes />
      <h2>Cambiar contraseña</h2>
      <p>
        {estado.sesion.isOwner || estado.sesion.aal === "aal2"
          ? "Para cambiarla te vamos a pedir, además de tu contraseña actual, un código de tu app autenticadora."
          : "Para cambiarla confirmá tu contraseña actual."}{" "}
        Al cambiarla, cerramos tus sesiones en los otros dispositivos.
      </p>
      <FormularioContrasena />
      <h2>Cambiar email</h2>
      <p>
        Vamos a mandar un enlace al email nuevo. Tu email actual no cambia hasta que abras ese enlace y confirmes.
        {estado.sesion.isOwner || estado.sesion.aal === "aal2"
          ? " Te vamos a pedir, además de tu contraseña actual, un código de tu app autenticadora."
          : " También vas a necesitar tu contraseña actual."}
      </p>
      <FormularioEmail />
    </section>
  );
}
