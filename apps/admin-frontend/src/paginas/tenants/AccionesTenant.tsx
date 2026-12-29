import { useRef, useState } from "react";
import {
  CLAVE_PERIODO_GRACIA,
  listarSettings,
  esEstadoTenant,
  transicionarTenant,
  type EstadoTenant,
  type Tenant,
  type Transicion,
} from "../../api/panel";
import { ErrorApi } from "../../api/cliente";
import { esAccionCancelada, useReautenticar } from "../../auth/Reautenticacion";
import { ETIQUETAS_ESTADO } from "../../compartido/EstadoTenant";
import { mensajeDeError } from "../../compartido/useCarga";
import { Boton } from "../../compartido/ui/Boton";
import { Tarjeta } from "../../compartido/ui/Tarjeta";

interface Accion {
  transicion: Transicion;
  etiqueta: string;
  ok: string;
}

/** Acciones permitidas por estado (ARCHITECTURE.md §2.2). `purging` (purga en curso) y `purged` (terminal): sin acciones. */
const ACCIONES: Record<EstadoTenant, readonly Accion[]> = {
  active: [
    { transicion: "suspender", etiqueta: "Suspender", ok: "Negocio suspendido." },
    { transicion: "dar-de-baja", etiqueta: "Dar de baja", ok: "Negocio dado de baja." },
  ],
  suspended: [
    { transicion: "levantar-suspension", etiqueta: "Levantar suspensión", ok: "Suspensión levantada." },
    { transicion: "dar-de-baja", etiqueta: "Dar de baja", ok: "Negocio dado de baja." },
  ],
  inactive: [{ transicion: "reactivar", etiqueta: "Reactivar", ok: "Negocio reactivado." }],
  purging: [],
  purged: [],
};

/** El estado real puede no ser el de la pantalla (otro admin lo cambió): sale del texto del servidor. */
function mensajeDeTransicion(e: unknown, a: Accion): string {
  if (e instanceof ErrorApi && e.codigo === "purga_en_curso") {
    return "La purga de este negocio está en curso: no admite cambios de estado.";
  }
  if (e instanceof ErrorApi && e.codigo === "transicion_invalida") {
    const estado = /estado '(\w+)'/.exec(e.message)?.[1];
    if (estado !== undefined && esEstadoTenant(estado)) {
      return `No se puede ${a.etiqueta.toLowerCase()} un negocio en estado «${ETIQUETAS_ESTADO[estado].toLowerCase()}».`;
    }
  }
  return mensajeDeError(e);
}

export function accionesPermitidas(estado: string): readonly Accion[] {
  return esEstadoTenant(estado) ? ACCIONES[estado] : [];
}

/** Botones de ciclo de vida del tenant. Dar de baja pide una confirmación fuerte (hay que escribir el slug). */
export function AccionesTenant({ tenant, alCambiar }: { tenant: Tenant; alCambiar: () => void }) {
  const reautenticar = useReautenticar();
  const [error, setError] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [confirmando, setConfirmando] = useState(false);
  const [dias, setDias] = useState<number | null>(null);
  const [escrito, setEscrito] = useState("");
  const enCurso = useRef(false);

  async function ejecutar(a: Accion) {
    // Doble clic o Enter repetido: mientras una acción está en curso no sale otra.
    if (enCurso.current) return;
    enCurso.current = true;
    setError(null);
    setAviso(null);
    setOcupado(true);
    try {
      await reautenticar(() => transicionarTenant(tenant.id, a.transicion));
      setConfirmando(false);
      setEscrito("");
      setAviso(a.ok);
    } catch (e) {
      if (esAccionCancelada(e)) {
        setAviso("Cancelaste la verificación: no se hizo ningún cambio.");
        return;
      }
      // 409: otro admin (o el job de purga) ya cambió el estado; se recarga para mostrar el real.
      setError(mensajeDeTransicion(e, a));
    } finally {
      enCurso.current = false;
      setOcupado(false);
      alCambiar();
    }
  }

  async function pedirBaja() {
    setError(null);
    setAviso(null);
    setEscrito("");
    setConfirmando(true);
    try {
      const s = await listarSettings();
      const valor = s[CLAVE_PERIODO_GRACIA];
      setDias(typeof valor === "number" ? valor : null);
    } catch {
      setDias(null);
    }
  }

  const acciones = accionesPermitidas(tenant.status);
  const baja = acciones.find((a) => a.transicion === "dar-de-baja");

  return (
    <Tarjeta titulo="Ciclo de vida">
      {tenant.status === "purged" && (
        <p>Este negocio fue purgado: sus datos personales se anonimizaron y no admite ninguna acción.</p>
      )}
      {tenant.status === "purging" && (
        <p>La purga de este negocio está en curso: no admite ninguna acción hasta que termine.</p>
      )}
      {tenant.status === "inactive" && (
        <p>Está de baja y dentro del período de gracia: se puede reactivar hasta que el proceso de purga lo anonimice.</p>
      )}
      {acciones.length > 0 && (
        <div className="acciones">
          {acciones.map((a) =>
            a.transicion === "dar-de-baja" ? (
              <Boton key={a.transicion} variante="peligro" disabled={ocupado} onClick={() => void pedirBaja()}>
                {a.etiqueta}
              </Boton>
            ) : (
              <Boton key={a.transicion} variante="secundario" disabled={ocupado} onClick={() => void ejecutar(a)}>
                {a.etiqueta}
              </Boton>
            ),
          )}
        </div>
      )}
      {confirmando && baja && (
        <div role="alertdialog" aria-labelledby="titulo-baja" className="confirmacion">
          <h3 id="titulo-baja">Confirmar la baja de {tenant.name}</h3>
          <p>
            El bot deja de responder y el panel del negocio queda bloqueado de inmediato. Los datos se conservan durante el
            período de gracia
            {dias === null ? " (configurable en Configuración)" : ` de ${dias} días`}, contado desde hoy; en ese plazo se
            puede reactivar.
          </p>
          <p>
            <strong>Pasado el período de gracia, la purga es irreversible:</strong> se anonimizan los clientes y el
            personal, se eliminan las credenciales de las integraciones y se borran las cuentas de acceso.
          </p>
          <label className="campo ui-etiqueta">
            Para confirmar, escribí la dirección web: <code>{tenant.slug}</code>
            <input className="ui-control" value={escrito} onChange={(e) => setEscrito(e.target.value)} autoComplete="off" />
          </label>
          <div className="acciones">
            <Boton
              variante="peligro"
              disabled={ocupado || escrito.trim() !== tenant.slug}
              onClick={() => void ejecutar(baja)}
            >
              Confirmar baja
            </Boton>
            <Boton variante="secundario" disabled={ocupado} onClick={() => setConfirmando(false)}>
              Cancelar
            </Boton>
          </div>
        </div>
      )}
      {aviso && <p role="status">{aviso}</p>}
      {error && <p role="alert">{error}</p>}
    </Tarjeta>
  );
}
