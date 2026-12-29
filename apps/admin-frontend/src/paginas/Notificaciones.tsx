import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { problemasNotificaciones, type CanalNotificacion } from "../api/panel";
import { ConCarga } from "../compartido/ConCarga";
import { textoDetalle } from "../compartido/nombresAuditoria";
import type { Tono } from "../compartido/EstadoTenant";
import { Tabla } from "../compartido/Tabla";
import { EstadoVacio } from "../compartido/ui/Estados";
import { Pastilla } from "../compartido/ui/Pastilla";
import { Select } from "../compartido/ui/Select";
import { useCarga } from "../compartido/useCarga";
import { fechaHora } from "../formato";
import { DescartarLimpieza } from "./DescartarLimpieza";

const esPendiente = (accion: string) => accion === "calendar_scrub_failed" || accion === "calendar_scrub_retry_failed";

const CANALES: Record<CanalNotificacion, string> = { telegram: "Telegram", whatsapp: "WhatsApp", email: "Email" };

/** Etiqueta legible del canal; un canal que el panel no conoce se muestra tal cual, sin romper la fila. */
export function etiquetaCanal(canal: string): string {
  return canal in CANALES ? CANALES[canal as CanalNotificacion] : canal;
}

function esCanal(valor: string): valor is CanalNotificacion {
  return valor in CANALES;
}

/** El backend manda una entrada por evento (su fila más nueva): la acción dice en qué quedó. */
const ESTADO_LIMPIEZA: Record<string, string> = {
  calendar_scrub_failed: "Sin resolver",
  calendar_scrub_retry_failed: "Reintento fallido",
  calendar_scrub_resolved: "Resuelta",
  calendar_scrub_discarded: "Descartada",
};

const TONO_LIMPIEZA: Record<string, Tono> = {
  calendar_scrub_failed: "alerta",
  calendar_scrub_retry_failed: "error",
  calendar_scrub_resolved: "exito",
};

/** El color refuerza el texto del estado; lo desconocido o descartado queda neutro. */
export function tonoDeLimpieza(accion: string): Tono {
  return TONO_LIMPIEZA[accion] ?? "neutro";
}

/** Notificaciones fallidas o atascadas (todos los tenants) y limpiezas de Google Calendar que fallaron. */
export function Notificaciones() {
  const [canal, setCanal] = useState<CanalNotificacion | "">("");
  const cargar = useCallback(() => problemasNotificaciones(canal === "" ? undefined : canal), [canal]);
  const { carga } = useCarga(cargar);
  const [descartadas, setDescartadas] = useState<ReadonlySet<string>>(new Set());
  return (
    <section>
      <h1>Notificaciones con problemas</h1>
      <div className="filtros">
        <Select
          etiqueta="Canal"
          ayuda="Filtra las notificaciones; las limpiezas de Calendar no dependen del canal."
          value={canal}
          onChange={(e) => setCanal(esCanal(e.target.value) ? e.target.value : "")}
        >
          <option value="">Todos</option>
          {Object.entries(CANALES).map(([valor, etiqueta]) => (
            <option key={valor} value={valor}>
              {etiqueta}
            </option>
          ))}
        </Select>
      </div>
      <ConCarga
        carga={carga}
        hijos={({ notificaciones, limpiezas_calendar: todas }) => {
          const limpiezas_calendar = todas.filter((l) => !descartadas.has(l.id));
          return (
          <>
            <h2>Notificaciones fallidas o pendientes hace más de 1 hora</h2>
            {notificaciones.length === 0 ? (
              <EstadoVacio titulo="No hay notificaciones con problemas." />
            ) : (
              <Tabla
                columnas={["Fecha (Buenos Aires)", "Negocio", "Canal", "Estado", "Reintentos", "Último error"]}
                filas={notificaciones.map((n) => ({
                  id: n.id,
                  celdas: [
                    fechaHora(n.created_at),
                    <Link to={`/tenants/${n.tenant_id}`}>Ver negocio</Link>,
                    etiquetaCanal(n.channel),
                    <Pastilla tono={n.status === "failed" ? "error" : "alerta"}>
                      {n.status === "failed" ? "Fallida" : "Pendiente"}
                    </Pastilla>,
                    n.retry_count,
                    n.last_error ?? "—",
                  ],
                }))}
              />
            )}
            <h2>Limpiezas de Google Calendar fallidas</h2>
            <p>
              Eventos que no se pudieron anonimizar. El proceso diario los reintenta; cada evento queda sin resolver hasta
              que una fila lo marca como resuelto.
            </p>
            {limpiezas_calendar.length === 0 ? (
              <EstadoVacio titulo="No hay limpiezas pendientes." />
            ) : (
              <Tabla
                columnas={["Fecha (Buenos Aires)", "Estado", "Negocio", "Detalle", "Acciones"]}
                filas={limpiezas_calendar.map((l) => ({
                  id: l.id,
                  celdas: [
                    fechaHora(l.created_at),
                    <Pastilla tono={tonoDeLimpieza(l.action)}>
                      {ESTADO_LIMPIEZA[l.action] ?? l.action}
                      {typeof l.metadata?.intentos === "number" && l.action !== "calendar_scrub_resolved" && l.action !== "calendar_scrub_discarded"
                        ? ` (${l.metadata.intentos} intentos)`
                        : ""}
                    </Pastilla>,
                    l.tenant_id ? <Link to={`/tenants/${l.tenant_id}`}>Ver negocio</Link> : "—",
                    l.metadata ? textoDetalle(l.metadata) : "—",
                    esPendiente(l.action) && l.tenant_id && typeof l.metadata?.event_id === "string" ? (
                      <DescartarLimpieza
                        tenantId={l.tenant_id}
                        eventId={l.metadata.event_id}
                        alDescartar={() => setDescartadas((prev) => new Set(prev).add(l.id))}
                      />
                    ) : (
                      "—"
                    ),
                  ],
                }))}
              />
            )}
          </>
          );
        }}
      />
    </section>
  );
}
