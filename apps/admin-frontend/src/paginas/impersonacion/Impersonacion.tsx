import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import {
  MOTIVO_MAXIMO,
  impersonarBookings,
  impersonarClientes,
  impersonarPacks,
  impersonarProfesionales,
  impersonarServicios,
  obtenerTenant,
} from "../../api/panel";
import { ConCarga } from "../../compartido/ConCarga";
import type { Tono } from "../../compartido/EstadoTenant";
import { Tabla as TablaDeDatos, type Fila } from "../../compartido/Tabla";
import { Boton } from "../../compartido/ui/Boton";
import { Campo } from "../../compartido/ui/Campo";
import { Etiquetado } from "../../compartido/ui/Etiquetado";
import { EstadoVacio } from "../../compartido/ui/Estados";
import { Chip, Pastilla } from "../../compartido/ui/Pastilla";
import { useCarga, type Carga } from "../../compartido/useCarga";
import { fechaHora, hoyBuenosAires, sumarDias } from "../../formato";
import { largoDelMotivo, validarMotivo } from "../../compartido/motivo";
import "./impersonacion.css";

type Vista = "turnos" | "clientes" | "servicios" | "profesionales" | "packs";

const VISTAS: readonly { id: Vista; etiqueta: string }[] = [
  { id: "turnos", etiqueta: "Turnos" },
  { id: "clientes", etiqueta: "Clientes" },
  { id: "servicios", etiqueta: "Servicios" },
  { id: "profesionales", etiqueta: "Profesionales" },
  { id: "packs", etiqueta: "Packs" },
];

const CODIGO_MOTIVO_INVALIDO = "motivo_invalido";

/** Pide el motivo con el que se van a ver los datos. Solo vive en memoria: no se guarda en ningún storage. */
function FormularioMotivo({
  inicial,
  errorExterno,
  alConfirmar,
  alCancelar,
}: {
  inicial: string;
  errorExterno: string | null;
  alConfirmar: (motivo: string) => void;
  alCancelar?: () => void;
}) {
  const [texto, setTexto] = useState(inicial);
  const [error, setError] = useState<string | null>(errorExterno);
  const largo = largoDelMotivo(texto);

  function confirmar(e: FormEvent) {
    e.preventDefault();
    const r = validarMotivo(texto);
    if (r.error !== null) {
      setError(r.error);
      return;
    }
    setError(null);
    alConfirmar(r.motivo);
  }

  return (
    <form className="ui-tarjeta panel formulario" onSubmit={confirmar} aria-labelledby="titulo-motivo">
      <h2 id="titulo-motivo">¿Por qué vas a ver los datos de este negocio?</h2>
      <p>
        Vas a ver datos personales. El motivo queda registrado en la auditoría con cada consulta: no incluyas datos
        personales (nombres, teléfonos, emails).
      </p>
      <Etiquetado etiqueta="Motivo">
        {(atributos) => (
          <textarea
            {...atributos}
            className="ui-control"
            rows={3}
            required
            value={texto}
            aria-invalid={error !== null}
            aria-describedby={error ? "error-motivo contador-motivo" : "contador-motivo"}
            onChange={(e) => setTexto(e.target.value)}
          />
        )}
      </Etiquetado>
      <p id="contador-motivo">
        {largo} de {MOTIVO_MAXIMO} caracteres
      </p>
      {error && (
        <p id="error-motivo" role="alert">
          {error}
        </p>
      )}
      <div className="acciones">
        <Boton type="submit">Ver datos</Boton>
        {alCancelar && (
          <Boton variante="secundario" onClick={alCancelar}>
            Cancelar
          </Boton>
        )}
      </div>
    </form>
  );
}

/**
 * Carga de una vista de impersonación: si el backend rechaza el motivo (422 `motivo_invalido`) avisa para volver a
 * pedirlo en vez de dejar un error suelto.
 */
function useCargaConMotivo<T>(cargar: () => Promise<T>, alMotivoInvalido: (mensaje: string) => void): Carga<T> {
  const { carga } = useCarga(cargar);
  const aviso = useRef(alMotivoInvalido);
  useEffect(() => {
    aviso.current = alMotivoInvalido;
  });
  useEffect(() => {
    if (carga.tipo === "error" && carga.codigo === CODIGO_MOTIVO_INVALIDO) aviso.current(carga.mensaje);
  }, [carga]);
  return carga;
}

/**
 * Vista de impersonación (§2.11.4): lo que ve el dashboard de un tenant, **solo lectura**. Esta pantalla no tiene
 * formularios de edición ni botones de acción sobre los datos; el backend además solo expone GET para esto.
 * Antes de mostrar nada pide el motivo, que se manda en cada consulta.
 */
export function Impersonacion() {
  const { id = "" } = useParams();
  const [vista, setVista] = useState<Vista>("turnos");
  const [motivo, setMotivo] = useState<string | null>(null);
  /** Último motivo confirmado: sirve para no perder lo escrito si el backend lo rechaza. */
  const [borrador, setBorrador] = useState("");
  const [cambiando, setCambiando] = useState(false);
  const [errorMotivo, setErrorMotivo] = useState<string | null>(null);
  const cargarTenant = useCallback(() => obtenerTenant(id), [id]);
  const { carga } = useCarga(cargarTenant);
  const nombre = carga.tipo === "lista" ? carga.datos.name : null;

  const motivoRechazado = useCallback((mensaje: string) => {
    setMotivo(null);
    setCambiando(false);
    setErrorMotivo(mensaje);
  }, []);

  return (
    <section>
      <div className="banner-solo-lectura" role="status">
        <strong>Modo solo lectura</strong>
        {nombre ? ` — viendo ${nombre}.` : "."} No se puede modificar nada desde esta vista. Cada consulta queda
        registrada en la auditoría.
      </div>
      <p>
        <Link className="volver" to={`/tenants/${id}`}>← Salir de la vista (ficha del negocio)</Link>
      </p>
      <h1>Vista del negocio</h1>
      {motivo === null || cambiando ? (
        <FormularioMotivo
          inicial={borrador}
          errorExterno={errorMotivo}
          alConfirmar={(m) => {
            setMotivo(m);
            setBorrador(m);
            setCambiando(false);
            setErrorMotivo(null);
          }}
          alCancelar={motivo === null ? undefined : () => setCambiando(false)}
        />
      ) : (
        <>
          <p>
            Motivo de la consulta: <q>{motivo}</q>{" "}
            <Boton variante="secundario" onClick={() => setCambiando(true)}>
              Cambiar el motivo
            </Boton>
          </p>
          <nav aria-label="Datos del negocio" className="acciones">
            {VISTAS.map((v) => (
              <Chip key={v.id} seleccionado={vista === v.id} onClick={() => setVista(v.id)}>
                {v.etiqueta}
              </Chip>
            ))}
          </nav>
          {vista === "turnos" && <Turnos tenantId={id} motivo={motivo} alMotivoInvalido={motivoRechazado} />}
          {vista === "clientes" && <Clientes tenantId={id} motivo={motivo} alMotivoInvalido={motivoRechazado} />}
          {vista === "servicios" && <Servicios tenantId={id} motivo={motivo} alMotivoInvalido={motivoRechazado} />}
          {vista === "profesionales" && (
            <Profesionales tenantId={id} motivo={motivo} alMotivoInvalido={motivoRechazado} />
          )}
          {vista === "packs" && <Packs tenantId={id} motivo={motivo} alMotivoInvalido={motivoRechazado} />}
        </>
      )}
    </section>
  );
}

interface PropsVista {
  tenantId: string;
  motivo: string;
  alMotivoInvalido: (mensaje: string) => void;
}

function Tabla({ columnas, filas }: { columnas: string[]; filas: Fila[] }) {
  if (filas.length === 0) return <EstadoVacio titulo="No hay datos para mostrar." />;
  return <TablaDeDatos columnas={columnas} filas={filas} />;
}

const TONOS_TURNO: Record<string, Tono> = { pending: "alerta", confirmed: "exito", cancelled: "error" };

/** El color refuerza el texto del estado del turno; lo terminado o desconocido queda neutro. */
export function tonoDeTurno(estado: string): Tono {
  return TONOS_TURNO[estado] ?? "neutro";
}

const ESTADOS_TURNO: Record<string, string> = {
  pending: "Pendiente",
  confirmed: "Confirmado",
  cancelled: "Cancelado",
  completed: "Completado",
};

/** Nombres visibles del canal del cliente y del pago del pack; un valor desconocido se muestra tal cual. */
const CANALES_CLIENTE: Readonly<Record<string, string>> = {
  telegram: "Telegram",
  whatsapp: "WhatsApp",
  web: "Web",
  email: "Email",
  dashboard: "Panel del negocio",
};

const ESTADOS_PAGO: Readonly<Record<string, string>> = {
  not_required: "No corresponde",
  pending: "Pendiente",
  paid: "Pagado",
};

function Turnos({ tenantId, motivo, alMotivoInvalido }: PropsVista) {
  const hoy = hoyBuenosAires();
  const [desde, setDesde] = useState(sumarDias(hoy, -7));
  const [hasta, setHasta] = useState(sumarDias(hoy, 30));
  const [rango, setRango] = useState({ desde: sumarDias(hoy, -7), hasta: sumarDias(hoy, 30) });
  const cargar = useCallback(
    () => impersonarBookings(tenantId, `${rango.desde}T00:00:00-03:00`, `${rango.hasta}T23:59:59-03:00`, motivo),
    [tenantId, rango, motivo],
  );
  const carga = useCargaConMotivo(cargar, alMotivoInvalido);

  function aplicar(e: FormEvent) {
    e.preventDefault();
    if (desde && hasta) setRango({ desde, hasta });
  }

  return (
    <div>
      <h2>Turnos</h2>
      <form className="fila filtros" onSubmit={aplicar}>
        <Campo etiqueta="Desde" type="date" required value={desde} onChange={(e) => setDesde(e.target.value)} />
        <Campo etiqueta="Hasta" type="date" required value={hasta} onChange={(e) => setHasta(e.target.value)} />
        <Boton type="submit">Ver turnos</Boton>
      </form>
      <ConCarga
        carga={carga}
        hijos={(turnos) => (
          <Tabla
            columnas={["Inicio (Buenos Aires)", "Cliente", "Servicio", "Profesional", "Estado"]}
            filas={turnos.map((t) => ({
              id: t.id,
              celdas: [
                fechaHora(t.start_at),
                t.customer_name,
                t.service_name,
                t.professional_name,
                <Pastilla tono={tonoDeTurno(t.status)}>{ESTADOS_TURNO[t.status] ?? t.status}</Pastilla>,
              ],
            }))}
          />
        )}
      />
    </div>
  );
}

function Clientes({ tenantId, motivo, alMotivoInvalido }: PropsVista) {
  const cargar = useCallback(() => impersonarClientes(tenantId, motivo), [tenantId, motivo]);
  const carga = useCargaConMotivo(cargar, alMotivoInvalido);
  return (
    <div>
      <h2>Clientes</h2>
      <ConCarga
        carga={carga}
        hijos={(clientes) => (
          <Tabla
            columnas={["Nombre", "Teléfono", "Canal"]}
            filas={clientes.map((c) => ({
              id: c.id,
              celdas: [
                c.deleted_at ? "(anonimizado)" : (c.name ?? "—"),
                c.phone ?? "—",
                c.channel === null ? "—" : (CANALES_CLIENTE[c.channel] ?? c.channel),
              ],
            }))}
          />
        )}
      />
    </div>
  );
}

function Servicios({ tenantId, motivo, alMotivoInvalido }: PropsVista) {
  const cargar = useCallback(() => impersonarServicios(tenantId, motivo), [tenantId, motivo]);
  const carga = useCargaConMotivo(cargar, alMotivoInvalido);
  return (
    <div>
      <h2>Servicios</h2>
      <ConCarga
        carga={carga}
        hijos={(servicios) => (
          <Tabla
            columnas={["Nombre", "Duración (min)", "Precio"]}
            filas={servicios.map((s) => ({ id: s.id, celdas: [s.name, s.duration_minutes, s.price ?? "—"] }))}
          />
        )}
      />
    </div>
  );
}

function Profesionales({ tenantId, motivo, alMotivoInvalido }: PropsVista) {
  const cargar = useCallback(() => impersonarProfesionales(tenantId, motivo), [tenantId, motivo]);
  const carga = useCargaConMotivo(cargar, alMotivoInvalido);
  return (
    <div>
      <h2>Profesionales</h2>
      <ConCarga
        carga={carga}
        hijos={(profesionales) => (
          <Tabla
            columnas={["Nombre", "Activo"]}
            filas={profesionales.map((p) => ({ id: p.id, celdas: [p.name, p.is_active ? "Sí" : "No"] }))}
          />
        )}
      />
    </div>
  );
}

function Packs({ tenantId, motivo, alMotivoInvalido }: PropsVista) {
  const cargar = useCallback(() => impersonarPacks(tenantId, motivo), [tenantId, motivo]);
  const carga = useCargaConMotivo(cargar, alMotivoInvalido);
  return (
    <div>
      <h2>Packs</h2>
      <ConCarga
        carga={carga}
        hijos={(packs) => (
          <Tabla
            columnas={["Sesiones usadas", "Pago", "Vence (Buenos Aires)"]}
            filas={packs.map((p) => ({
              id: p.id,
              celdas: [
                `${p.used_sessions} de ${p.total_sessions}`,
                ESTADOS_PAGO[p.payment_status] ?? p.payment_status,
                fechaHora(p.expires_at),
              ],
            }))}
          />
        )}
      />
    </div>
  );
}
