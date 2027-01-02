import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { problemasNotificaciones, type CanalNotificacion, type ProblemasNotificaciones } from "../api/panel";
import { EstadoCargando, EstadoError, EstadoVacio } from "../compartido/ui/Estados";
import { Select } from "../compartido/ui/Select";
import { textoDetalle } from "../compartido/nombresAuditoria";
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

/** Notificaciones fallidas o atascadas (todos los tenants) y limpiezas de Google Calendar que fallaron. */
export function Notificaciones() {
  const [canal, setCanal] = useState<CanalNotificacion | "">("");
  const [descartadas, setDescartadas] = useState<ReadonlySet<string>>(new Set());
  return (
    <section className="pantalla">
      <h1>Avisos con fallas</h1>
      <Select
        etiqueta="Canal"
        ayuda="Filtra los avisos; las limpiezas de Calendar no dependen del canal."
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
      {/* Uno por canal: al cambiar no quedan los datos ni el error del anterior, y su respuesta tardía se descarta. */}
      <AvisosDelCanal
        key={canal}
        canal={canal}
        descartadas={descartadas}
        alDescartar={(id) => setDescartadas((prev) => new Set(prev).add(id))}
      />
    </section>
  );
}

interface FiltroDeAvisos {
  canal: CanalNotificacion | "";
  descartadas: ReadonlySet<string>;
  alDescartar: (id: string) => void;
}

/** La conexión que trae la limpieza: su id, `null` si no se conoce, o nada si la fila no la informa. */
function conexionDe(valor: unknown): string | null | undefined {
  return typeof valor === "string" || valor === null ? valor : undefined;
}

function AvisosDelCanal({ canal, descartadas, alDescartar }: FiltroDeAvisos) {
  const cargar = useCallback(() => problemasNotificaciones(canal === "" ? undefined : canal), [canal]);
  const { carga, recargar } = useCarga(cargar);
  if (carga.tipo === "cargando") return <EstadoCargando />;
  if (carga.tipo === "error") return <EstadoError mensaje="No pudimos cargar los avisos." alReintentar={recargar} />;
  return <Avisos datos={carga.datos} canal={canal} descartadas={descartadas} alDescartar={alDescartar} />;
}

function Avisos({
  datos,
  canal,
  descartadas,
  alDescartar,
}: FiltroDeAvisos & { datos: ProblemasNotificaciones }) {
  const limpiezas = datos.limpiezas_calendar.filter((l) => !descartadas.has(l.id));
  return (
    <>
      <h2>Fallidos o pendientes hace más de 1 hora</h2>
      {datos.notificaciones.length === 0 ? (
        <EstadoVacio titulo={canal === "" ? "Todo se está entregando." : "No hay avisos con fallas en ese canal."} />
      ) : (
        <ul className="filas filas-tarjeta" aria-label="Avisos">
          {datos.notificaciones.map((n) => (
            <li key={n.id} className="fila-dato">
              <div>
                <span className="fila-titulo">
                  {etiquetaCanal(n.channel)} · {n.status === "failed" ? "Fallida" : "Pendiente"}
                </span>
                <span className="fila-detalle">{n.last_error ?? "Sin detalle del error"}</span>
                <span className="fila-detalle">
                  {fechaHora(n.created_at)} · {n.retry_count === 1 ? "1 reintento" : `${n.retry_count} reintentos`}
                </span>
              </div>
              <Link to={`/tenants/${n.tenant_id}`} className="ui-enlace-suelto">Ver negocio</Link>
            </li>
          ))}
        </ul>
      )}
      <h2>Limpiezas de Google Calendar fallidas</h2>
      <p>
        Eventos que no se pudieron anonimizar. El proceso diario los reintenta; cada evento queda sin resolver hasta que una
        fila lo marca como resuelto.
      </p>
      {limpiezas.length === 0 ? (
        <EstadoVacio titulo="No hay limpiezas pendientes." />
      ) : (
        <ul className="filas filas-tarjeta" aria-label="Limpiezas">
          {limpiezas.map((l) => (
            <li key={l.id} className="fila-dato">
              <div>
                <span className="fila-titulo">
                  {ESTADO_LIMPIEZA[l.action] ?? l.action}
                  {typeof l.metadata?.intentos === "number" && l.action !== "calendar_scrub_resolved" && l.action !== "calendar_scrub_discarded"
                    ? ` (${l.metadata.intentos} intentos)`
                    : ""}
                </span>
                <span className="fila-detalle">{l.metadata ? textoDetalle(l.metadata) : "Sin detalle"}</span>
                <span className="fila-detalle">{fechaHora(l.created_at)}</span>
                {esPendiente(l.action) && l.tenant_id && typeof l.metadata?.event_id === "string" && (
                  <DescartarLimpieza
                    tenantId={l.tenant_id}
                    eventId={l.metadata.event_id}
                    conexion={conexionDe(l.metadata.integration_id)}
                    alDescartar={() => alDescartar(l.id)}
                  />
                )}
              </div>
              {l.tenant_id && (
                <Link to={`/tenants/${l.tenant_id}`} className="ui-enlace-suelto">Ver negocio</Link>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
