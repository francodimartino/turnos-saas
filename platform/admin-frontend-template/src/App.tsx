import { Navigate, Route, Routes } from "react-router-dom";
import { ProveedorReautenticacion } from "./auth/Reautenticacion";
import { RutaProtegida } from "./auth/RutaProtegida";
import { Layout } from "./layout/Layout";
import { Auditoria } from "./paginas/Auditoria";
import { CambiarContrasena } from "./paginas/cuenta/CambiarContrasena";
import { Impersonacion } from "./paginas/impersonacion/Impersonacion";
import { Inicio } from "./paginas/Inicio";
import { Login } from "./paginas/Login";
import { MfaEnrolar } from "./paginas/MfaEnrolar";
import { MfaVerificar } from "./paginas/MfaVerificar";
import { NoEncontrada } from "./paginas/NoEncontrada";
import { Notificaciones } from "./paginas/Notificaciones";
import { Settings } from "./paginas/Settings";
import { FichaTenant } from "./paginas/tenants/FichaTenant";
import { ListaTenants } from "./paginas/tenants/ListaTenants";
import { NuevoTenant } from "./paginas/tenants/NuevoTenant";

export function App() {
  return (
    <ProveedorReautenticacion>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/mfa/enrolar" element={<MfaEnrolar />} />
        <Route path="/mfa/verificar" element={<MfaVerificar />} />
        <Route element={<RutaProtegida />}>
          <Route element={<Layout />}>
            <Route index element={<Inicio />} />
            <Route path="/tenants" element={<ListaTenants />} />
            <Route path="/tenants/nuevo" element={<NuevoTenant />} />
            <Route path="/tenants/:id" element={<FichaTenant />} />
            <Route path="/tenants/:id/auditoria" element={<Auditoria />} />
            <Route path="/tenants/:id/impersonar" element={<Impersonacion />} />
            <Route path="/avisos-con-fallas" element={<Notificaciones />} />
            <Route path="/notificaciones" element={<Navigate to="/avisos-con-fallas" replace />} />
            <Route path="/configuracion" element={<Settings />} />
            <Route path="/configuracion/contrasena" element={<CambiarContrasena />} />
            <Route path="*" element={<NoEncontrada />} />
          </Route>
        </Route>
      </Routes>
    </ProveedorReautenticacion>
  );
}
