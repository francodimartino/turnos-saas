import { useState } from "react";
import { useSesion } from "../../auth/SesionContext";
import { TEXTO_CAMBIAR, TEXTO_CIERRA_SESIONES, TEXTO_PIDE_CODIGO } from "../../compartido/contrasena/useCambioContrasena";
import { InvitacionesPendientes } from "../../compartido/InvitacionesPendientes";
import { VolverAHoy } from "../../compartido/VolverAHoy";
import { FormularioContrasena } from "./FormularioContrasena";
import { FormularioEmail } from "./FormularioEmail";
import "../../compartido/ajustes.css";

/** Datos de la propia cuenta, para cualquier persona con sesión en el panel. */
export function PaginaCuenta() {
  const { estado } = useSesion();
  // Cambiar la clave arma el formulario de nuevo, con los campos vacíos.
  const [vueltas, setVueltas] = useState({ contrasena: 0, email: 0 });
  if (estado.estado !== "activa") return null;
  return (
    <section className="ajustes">
      <VolverAHoy />
      <h1 tabIndex={-1} data-foco-de-respaldo>
        Mi cuenta
      </h1>
      <InvitacionesPendientes />
      <h2>{TEXTO_CAMBIAR}</h2>
      <p>
        {estado.sesion.isOwner || estado.sesion.aal === "aal2"
          ? TEXTO_PIDE_CODIGO
          : "Para cambiarla confirmá tu contraseña actual."}{" "}
        {TEXTO_CIERRA_SESIONES}
      </p>
      <FormularioContrasena
        key={`contrasena-${vueltas.contrasena}`}
        alCerrar={() => setVueltas((v) => ({ ...v, contrasena: v.contrasena + 1 }))}
      />
      <h2>Cambiar email</h2>
      <p>
        Vamos a mandar un enlace al email nuevo. Tu email actual no cambia hasta que abras ese enlace y confirmes.
        {estado.sesion.isOwner || estado.sesion.aal === "aal2"
          ? " Te vamos a pedir, además de tu contraseña actual, un código de tu app autenticadora."
          : " También vas a necesitar tu contraseña actual."}
      </p>
      <FormularioEmail key={`email-${vueltas.email}`} alCerrar={() => setVueltas((v) => ({ ...v, email: v.email + 1 }))} />
    </section>
  );
}
