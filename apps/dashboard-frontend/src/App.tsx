import { Navigate, Route, Routes } from "react-router-dom";
import { RutaProtegida } from "./auth/RutaProtegida";
import { useAbandonoDeMfa } from "./auth/useAbandonoDeMfa";
import { Layout } from "./layout/Layout";
import { PaginaProfesionales } from "./paginas/catalogo/PaginaProfesionales";
import { PaginaClientes } from "./paginas/clientes/PaginaClientes";
import { PaginaStaff } from "./paginas/staff/PaginaStaff";
import { PaginaServicios } from "./paginas/catalogo/PaginaServicios";
import { PaginaDisponibilidad } from "./paginas/disponibilidad/PaginaDisponibilidad";
import { PaginaPacks } from "./paginas/packs/PaginaPacks";
import { PaginaPasarTurnos } from "./paginas/traspaso/PaginaPasarTurnos";
import { CancelacionEnBloque } from "./paginas/turnos/CancelacionEnBloque";
import { PaginaTurnos } from "./paginas/turnos/PaginaTurnos";
import { PaginaApariencia } from "./paginas/apariencia/PaginaApariencia";
import { PaginaAvisos } from "./paginas/avisos/PaginaAvisos";
import { ConfirmarEmail } from "./paginas/cuenta/ConfirmarEmail";
import { PaginaCuenta } from "./paginas/cuenta/PaginaCuenta";
import { PaginaLocal } from "./paginas/local/PaginaLocal";
import { CalendarCallback } from "./paginas/CalendarCallback";
import { AceptarInvitacion } from "./paginas/AceptarInvitacion";
import { ElegirNegocio } from "./paginas/ElegirNegocio";
import { InvitacionANegocio } from "./paginas/invitaciones/InvitacionANegocio";
import { PaginaHoy } from "./paginas/hoy/PaginaHoy";
import { Login } from "./paginas/Login";
import { NuevaContrasena } from "./paginas/recuperar/NuevaContrasena";
import { Recuperar } from "./paginas/recuperar/Recuperar";
import { MfaEnrolar } from "./paginas/MfaEnrolar";
import { MfaVerificar } from "./paginas/MfaVerificar";

export function App() {
  useAbandonoDeMfa();
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/recuperar" element={<Recuperar />} />
      <Route path="/recuperar/nueva" element={<NuevaContrasena />} />
      <Route path="/cuenta/confirmar-email" element={<ConfirmarEmail />} />
      <Route path="/invitacion" element={<AceptarInvitacion />} />
      <Route path="/invitaciones/:invitacionId" element={<InvitacionANegocio />} />
      <Route path="/elegir-negocio" element={<ElegirNegocio />} />
      <Route path="/mfa/enrolar" element={<MfaEnrolar />} />
      <Route path="/mfa/verificar" element={<MfaVerificar />} />
      <Route element={<RutaProtegida />}>
        <Route element={<Layout />}>
          <Route index element={<PaginaHoy />} />
          <Route path="turnos" element={<PaginaTurnos />} />
          <Route path="cancelar-por-email" element={<CancelacionEnBloque />} />
          <Route path="clientes" element={<PaginaClientes />} />
          <Route path="equipo" element={<PaginaStaff />} />
          <Route path="calendar/callback" element={<CalendarCallback />} />
          <Route path="servicios" element={<PaginaServicios />} />
          <Route path="packs" element={<PaginaPacks />} />
          <Route path="profesionales" element={<PaginaProfesionales />} />
          <Route path="profesionales/:profesionalId/turnos" element={<PaginaPasarTurnos />} />
          <Route path="disponibilidad" element={<PaginaDisponibilidad />} />
          <Route path="local" element={<PaginaLocal />} />
          <Route path="apariencia" element={<PaginaApariencia />} />
          <Route path="avisos" element={<PaginaAvisos />} />
          <Route path="cuenta" element={<PaginaCuenta />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
