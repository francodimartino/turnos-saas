import { useCallback } from "react";
import { Link, useParams } from "react-router-dom";
import { obtenerTenant, type Tenant } from "../../api/panel";
import { EstadoTenantBadge } from "../../compartido/EstadoTenant";
import { EstadoCargando, EstadoError } from "../../compartido/ui/Estados";
import { Tarjeta } from "../../compartido/ui/Tarjeta";
import { useCarga } from "../../compartido/useCarga";
import { fechaCalendario, fechaHora } from "../../formato";
import { AccionesTenant } from "./AccionesTenant";
import { SeccionFacturacion } from "./SeccionFacturacion";
import { SeccionResetTotp } from "./SeccionResetTotp";
import { SeccionSlug } from "./SeccionSlug";
import { SeccionInvitacion } from "./SeccionInvitacion";
import { SeccionTelegram } from "./SeccionTelegram";
import "./ficha.css";

/** La base solo admite `pilot` (`check plan in (...)`); un plan que el panel no conoce se muestra tal cual. */
const PLANES: Readonly<Record<string, string>> = { pilot: "Piloto" };

export function FichaTenant() {
  const { id = "" } = useParams();
  const cargar = useCallback(() => obtenerTenant(id), [id]);
  const { carga, recargar } = useCarga(cargar);

  return (
    <section className="pantalla">
      <p className="volver">
        <Link to="/tenants" className="ui-enlace-suelto">‹ Negocios</Link>
      </p>
      {carga.tipo === "cargando" ? (
        <EstadoCargando />
      ) : carga.tipo === "error" ? (
        <EstadoError mensaje={carga.mensaje} alReintentar={recargar} />
      ) : (
        <Ficha t={carga.datos} recargar={recargar} />
      )}
    </section>
  );
}

function Ficha({ t, recargar }: { t: Tenant; recargar: () => void }) {
  // En borrado o borrado no hay soporte, segundo factor, cambio de dirección ni bot.
  const borrado = t.status === "purged" || t.status === "purging";
  return (
    <>
      <h1>{t.name}</h1>
      <p>
        <EstadoTenantBadge estado={t.status} />
      </p>

      <Tarjeta titulo="Datos">
        <dl className="ficha">
          <dt>Dirección web</dt>
          <dd>agendemos.ar/{t.slug}</dd>
          <dt>Dueño</dt>
          <dd>
            {t.owner_nombre ?? "Sin nombre"}
            {t.owner_email && (
              <>
                <br />
                {t.owner_email}
              </>
            )}
          </dd>
          <dt>Plan</dt>
          <dd>{PLANES[t.plan] ?? t.plan}</dd>
          <dt>Pagado hasta</dt>
          <dd>{fechaCalendario(t.paid_until)}</dd>
          <dt>Alta</dt>
          <dd>{fechaHora(t.created_at)}</dd>
          {t.deactivated_at && (
            <>
              <dt>De baja desde</dt>
              <dd>{fechaHora(t.deactivated_at)}</dd>
            </>
          )}
        </dl>
        {!borrado && <SeccionSlug tenantId={t.id} slugActual={t.slug} alCambiar={recargar} />}
      </Tarjeta>

      <Tarjeta titulo="Soporte y registro">
        <nav aria-label="Soporte y registro">
          <ul className="filas filas-enmarcadas">
            {!borrado && (
              <li>
                <Link to={`/tenants/${t.id}/impersonar`} className="ui-enlace-suelto fila-enlace">
                  <span className="fila-titulo">Consulta de soporte</span>
                  <span className="fila-detalle">Ver sus datos, sin cambiar nada</span>
                </Link>
              </li>
            )}
            {/* Toda la fila es el enlace: así el foco dibuja un solo contorno. */}
            <li>
              <Link to={`/tenants/${t.id}/auditoria`} className="ui-enlace-suelto fila-enlace">
                <span className="fila-titulo">Auditoría</span>
                <span className="fila-detalle">Lo que pasó en este negocio</span>
              </Link>
            </li>
          </ul>
        </nav>
      </Tarjeta>

      <SeccionFacturacion tenantId={t.id} />
      {!borrado && <SeccionTelegram tenantId={t.id} />}

      {(!borrado || t.invitacion_pendiente) && (
        <Tarjeta titulo="Acceso del dueño">
          <SeccionInvitacion tenantId={t.id} pendiente={t.invitacion_pendiente} alCambiar={recargar} />
          {!borrado && <SeccionResetTotp tenantId={t.id} />}
        </Tarjeta>
      )}

      <AccionesTenant tenant={t} alCambiar={recargar} />
    </>
  );
}
