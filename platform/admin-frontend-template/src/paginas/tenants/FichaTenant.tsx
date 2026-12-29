import { useCallback } from "react";
import { Link, useParams } from "react-router-dom";
import { obtenerTenant } from "../../api/panel";
import { ConCarga } from "../../compartido/ConCarga";
import { PastillaEstadoTenant } from "../../compartido/EstadoTenant";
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
    <section className="ficha-negocio">
      <p>
        <Link className="volver" to="/tenants">← Negocios</Link>
      </p>
      <ConCarga
        carga={carga}
        hijos={(t) => (
          <>
            <h1>{t.name}</h1>
            <dl className="ui-tarjeta ficha">
              <dt>Estado</dt>
              <dd>
                <PastillaEstadoTenant estado={t.status} />
              </dd>
              <dt>Dirección web</dt>
              <dd>{t.slug}</dd>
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
            <nav aria-label="Vistas del negocio" className="acciones">
              <Link className="ui-boton ui-boton-secundario" to={`/tenants/${t.id}/auditoria`}>Auditoría</Link>
              {t.status !== "purged" && t.status !== "purging" && <Link className="ui-boton ui-boton-secundario" to={`/tenants/${t.id}/impersonar`}>Ver como el negocio (solo lectura)</Link>}
            </nav>
            <div className="ficha-secciones">
              <AccionesTenant tenant={t} alCambiar={recargar} />
              <SeccionInvitacion tenantId={t.id} pendiente={t.invitacion_pendiente} alCambiar={recargar} />
              {t.status !== "purged" && t.status !== "purging" && (
                <SeccionResetTotp tenantId={t.id} />
              )}
              {t.status !== "purged" && t.status !== "purging" && (
                <SeccionSlug tenantId={t.id} slugActual={t.slug} alCambiar={recargar} />
              )}
              <SeccionFacturacion tenantId={t.id} />
              {t.status !== "purged" && t.status !== "purging" && <SeccionTelegram tenantId={t.id} />}
            </div>
          </>
        )}
      />
    </section>
  );
}
