import { useEffect, useRef, useState } from "react";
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
import { Hoja } from "../../compartido/Hoja";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { Tarjeta } from "../../compartido/ui/Tarjeta";
import { mensajeDeError } from "../../compartido/useCarga";

interface Accion {
  transicion: Transicion;
  /** Verbo del error: «No se puede suspender un negocio…». */
  verbo: string;
  etiqueta: string;
  /** Qué hace, debajo del nombre en la zona de peligro. */
  explicacion: string;
  pregunta: (negocio: string) => string;
  confirmar: string;
  ok: string;
}

const SUSPENDER: Accion = {
  transicion: "suspender",
  verbo: "suspender",
  etiqueta: "Suspender negocio",
  explicacion: "Deja de funcionar hasta que lo reactives.",
  pregunta: (negocio) => `¿Suspender ${negocio}?`,
  confirmar: "Sí, suspender",
  ok: "Negocio suspendido.",
};

const BAJA: Accion = {
  transicion: "dar-de-baja",
  verbo: "dar de baja",
  etiqueta: "Dar de baja",
  explicacion: "Para cuando se va de Agendemos.",
  pregunta: (negocio) => `¿Dar de baja ${negocio}?`,
  confirmar: "Dar de baja",
  ok: "Negocio dado de baja.",
};

const reactivacion = (transicion: Transicion, ok: string): Accion => ({
  transicion,
  verbo: "reactivar",
  etiqueta: "Reactivar negocio",
  explicacion: "Vuelve a funcionar.",
  pregunta: (negocio) => `¿Reactivar ${negocio}?`,
  confirmar: "Sí, reactivar",
  ok,
});

/** Acciones permitidas por estado (ARCHITECTURE.md §2.2). `purging` (purga en curso) y `purged` (terminal): sin acciones. */
const ACCIONES: Record<EstadoTenant, readonly Accion[]> = {
  active: [SUSPENDER, BAJA],
  suspended: [reactivacion("levantar-suspension", "Suspensión levantada."), BAJA],
  inactive: [reactivacion("reactivar", "Negocio reactivado.")],
  purging: [],
  purged: [],
};

/** Lo que hace cada acción, para la hoja de confirmación (la baja tiene su propio texto). */
const CONSECUENCIAS: Partial<Record<Transicion, string>> = {
  suspender:
    "El bot deja de responder, no se pueden hacer reservas online y el panel del negocio queda bloqueado. Los datos se conservan y no corre ningún plazo de borrado.",
  "levantar-suspension": "Vuelven el bot, las reservas online y el acceso al panel del negocio.",
  reactivar: "Vuelven el bot, las reservas online y el acceso al panel del negocio, y deja de correr el plazo de borrado.",
};

/** El estado real puede no ser el de la pantalla (otro admin lo cambió): sale del texto del servidor. */
function mensajeDeTransicion(e: unknown, a: Accion): string {
  if (e instanceof ErrorApi && e.codigo === "purga_en_curso") {
    return "La purga de este negocio está en curso: no admite cambios de estado.";
  }
  if (e instanceof ErrorApi && e.codigo === "transicion_invalida") {
    const estado = /estado '(\w+)'/.exec(e.message)?.[1];
    if (estado !== undefined && esEstadoTenant(estado)) {
      return `No se puede ${a.verbo} un negocio en estado «${ETIQUETAS_ESTADO[estado].toLowerCase()}».`;
    }
  }
  return mensajeDeError(e);
}

export function accionesPermitidas(estado: string): readonly Accion[] {
  return esEstadoTenant(estado) ? ACCIONES[estado] : [];
}

/** Zona de peligro: cada cambio de estado se confirma en una hoja; la baja, además, escribiendo la dirección web. */
export function AccionesTenant({ tenant, alCambiar }: { tenant: Tenant; alCambiar: () => void }) {
  const reautenticar = useReautenticar();
  const [error, setError] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [pedida, setPedida] = useState<Accion | null>(null);
  const [dias, setDias] = useState<number | null>(null);
  const [escrito, setEscrito] = useState("");
  const enCurso = useRef(false);
  const mensaje = useRef<HTMLParagraphElement>(null);

  // La acción cambia los botones: el foco va al resultado.
  useEffect(() => {
    if (aviso !== null || error !== null) mensaje.current?.focus();
  }, [aviso, error]);

  async function ejecutar(a: Accion) {
    // Doble clic o Enter repetido: mientras una acción está en curso no sale otra.
    if (enCurso.current) return;
    enCurso.current = true;
    setError(null);
    setAviso(null);
    setOcupado(true);
    try {
      await reautenticar(() => transicionarTenant(tenant.id, a.transicion));
      setAviso(a.ok);
    } catch (e) {
      // 409: otro admin (o el job de purga) ya cambió el estado; se recarga para mostrar el real.
      if (esAccionCancelada(e)) setAviso("Cancelaste la verificación: no se hizo ningún cambio.");
      else setError(mensajeDeTransicion(e, a));
    } finally {
      setPedida(null);
      enCurso.current = false;
      setOcupado(false);
      alCambiar();
    }
  }

  async function pedir(a: Accion) {
    setError(null);
    setAviso(null);
    setEscrito("");
    setPedida(a);
    if (a.transicion !== "dar-de-baja") return;
    try {
      const s = await listarSettings();
      const valor = s[CLAVE_PERIODO_GRACIA];
      setDias(typeof valor === "number" ? valor : null);
    } catch {
      setDias(null);
    }
  }

  const acciones = accionesPermitidas(tenant.status);
  const esBaja = pedida?.transicion === "dar-de-baja";

  return (
    <Tarjeta titulo="Zona de peligro" className="zona-de-peligro">
      {tenant.status === "purged" && (
        <p>Este negocio fue purgado: sus datos personales se anonimizaron y no admite ninguna acción.</p>
      )}
      {tenant.status === "purging" && (
        <p>La purga de este negocio está en curso: no admite ninguna acción hasta que termine.</p>
      )}
      {tenant.status === "inactive" && (
        <p>Está de baja y dentro del período de gracia: se puede reactivar hasta que el proceso de purga lo anonimice.</p>
      )}
      {acciones.map((a) => (
        <div key={a.transicion}>
          <h3>{a.etiqueta}</h3>
          <p>{a.explicacion}</p>
          <Boton variante="secundario" disabled={ocupado} onClick={() => void pedir(a)}>
            {a.etiqueta}
          </Boton>
        </div>
      ))}
      {pedida && (
        <Hoja titulo={pedida.pregunta(tenant.name)} ocupada={ocupado} alCerrar={() => setPedida(null)}>
          {esBaja ? (
            <>
              <p className="aviso-fuerte">El bot deja de responder y el panel del negocio queda bloqueado de inmediato.</p>
              <p>
                Los datos se conservan durante el período de gracia
                {dias === null ? " (configurable en Configuración)" : ` de ${dias} días`}, contado desde hoy; en ese plazo se
                puede reactivar.
              </p>
              <p>
                <strong>Pasado el período de gracia, el borrado es definitivo:</strong> se anonimizan los clientes y el
                personal, se eliminan las credenciales de las integraciones y se borran las cuentas de acceso.
              </p>
              <Campo
                etiqueta={`Escribí ${tenant.slug} para confirmar`}
                value={escrito}
                onChange={(e) => setEscrito(e.target.value)}
                autoComplete="off"
              />
            </>
          ) : (
            <p>{CONSECUENCIAS[pedida.transicion]}</p>
          )}
          <div className="hoja-botones">
            <Boton
              variante={esBaja ? "peligro" : "primario"}
              disabled={ocupado || (esBaja && escrito.trim() !== tenant.slug)}
              onClick={() => void ejecutar(pedida)}
            >
              {ocupado ? "Confirmando…" : pedida.confirmar}
            </Boton>
            <Boton variante="secundario" disabled={ocupado} onClick={() => setPedida(null)}>
              Volver
            </Boton>
          </div>
        </Hoja>
      )}
      {aviso && (
        <p ref={mensaje} role="status" tabIndex={-1}>
          {aviso}
        </p>
      )}
      {error && (
        <p ref={mensaje} role="alert" tabIndex={-1}>
          {error}
        </p>
      )}
    </Tarjeta>
  );
}
