import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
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
import { Boton } from "../../compartido/ui/Boton";
import { EstadoCargando, EstadoError, EstadoVacio } from "../../compartido/ui/Estados";
import { Etiquetado } from "../../compartido/ui/Etiquetado";
import { Chip } from "../../compartido/ui/Pastilla";
import { useCarga, type Carga } from "../../compartido/useCarga";
import { fechaHora, hoyBuenosAires, sumarDias } from "../../formato";
import { largoDelMotivo, validarMotivo } from "../../compartido/motivo";
import "./soporte.css";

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
  negocio,
  inicial,
  errorExterno,
  alConfirmar,
  alCancelar,
}: {
  negocio: string;
  inicial: string;
  errorExterno: string | null;
  alConfirmar: (motivo: string) => void;
  alCancelar?: () => void;
}) {
  const [texto, setTexto] = useState(inicial);
  const [error, setError] = useState<string | null>(errorExterno);
  const area = useRef<HTMLTextAreaElement>(null);
  const largo = largoDelMotivo(texto);

  useEffect(() => {
    if (errorExterno !== null) area.current?.focus();
  }, [errorExterno]);

  function confirmar(e: FormEvent) {
    e.preventDefault();
    const r = validarMotivo(texto);
    if (r.error !== null) {
      setError(r.error);
      area.current?.focus();
      return;
    }
    setError(null);
    alConfirmar(r.motivo);
  }

  return (
    <form onSubmit={confirmar} noValidate aria-labelledby="titulo-soporte">
      <h1 id="titulo-soporte">Consulta de soporte</h1>
      <p>
        Vas a ver los datos de {negocio}, sin poder cambiar nada. Cada consulta queda en la auditoría con este motivo: no
        incluyas datos personales (nombres, teléfonos, emails).
      </p>
      <div className="ui-tarjeta">
        <Etiquetado
          etiqueta="Motivo"
          ayuda={`Obligatorio. ${largo} de ${MOTIVO_MAXIMO} caracteres.`}
          error={error ?? undefined}
        >
          {(atributos) => (
            <textarea
              {...atributos}
              ref={area}
              className="ui-control motivo-area"
              required
              value={texto}
              onChange={(e) => setTexto(e.target.value)}
            />
          )}
        </Etiquetado>
      </div>
      <Boton type="submit" className="boton-ancho">
        Ver datos
      </Boton>
      {alCancelar && (
        <Boton variante="secundario" className="boton-ancho" onClick={alCancelar}>
          Volver
        </Boton>
      )}
    </form>
  );
}

/**
 * Carga de una vista de impersonación: si el backend rechaza el motivo (422 `motivo_invalido`) avisa para volver a
 * pedirlo en vez de dejar un error suelto.
 */
function useCargaConMotivo<T>(
  cargar: () => Promise<T>,
  alMotivoInvalido: (mensaje: string) => void,
): { carga: Carga<T>; recargar: () => void } {
  const { carga, recargar } = useCarga(cargar);
  const aviso = useRef(alMotivoInvalido);
  useEffect(() => {
    aviso.current = alMotivoInvalido;
  });
  useEffect(() => {
    if (carga.tipo === "error" && carga.codigo === CODIGO_MOTIVO_INVALIDO) aviso.current(carga.mensaje);
  }, [carga]);
  return { carga, recargar };
}

/**
 * Consulta de soporte (§2.11.4): los datos de un negocio, **solo lectura**. Esta pantalla no tiene formularios de
 * edición ni botones de acción sobre los datos; el backend además solo expone lecturas para esto. Antes de mostrar
 * nada pide el motivo, que se manda en cada consulta.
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
  const { carga, recargar } = useCarga(cargarTenant);
  const nombre = carga.tipo === "lista" ? carga.datos.name : null;
  const titulo = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (nombre === null) return;
    const anterior = document.title;
    document.title = `Consulta · ${nombre}`;
    return () => {
      document.title = anterior;
    };
  }, [nombre]);

  // Al entrar a los datos, el formulario desaparece: el foco va al título de la lista.
  const viendo = motivo !== null && !cambiando;
  useEffect(() => {
    if (viendo) titulo.current?.focus();
  }, [viendo]);

  const motivoRechazado = useCallback((mensaje: string) => {
    setMotivo(null);
    setCambiando(false);
    setErrorMotivo(mensaje);
  }, []);

  if (carga.tipo !== "lista") {
    return (
      <section className="pantalla">
        <p className="volver">
          <Link to={`/tenants/${id}`} className="ui-enlace-suelto">‹ Ficha del negocio</Link>
        </p>
        {carga.tipo === "cargando" ? <EstadoCargando /> : <EstadoError mensaje={carga.mensaje} alReintentar={recargar} />}
      </section>
    );
  }

  if (motivo === null || cambiando) {
    return (
      <section className="pantalla">
        <p className="volver">
          <Link to={`/tenants/${id}`} className="ui-enlace-suelto">‹ {carga.datos.name}</Link>
        </p>
        <FormularioMotivo
          negocio={carga.datos.name}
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
      </section>
    );
  }

  const props = { tenantId: id, motivo, alMotivoInvalido: motivoRechazado };
  return (
    <section className="pantalla">
      <div className="franja-soporte" role="region" aria-label="Consulta de solo lectura">
        <p>
          <strong>Solo lectura · {carga.datos.name}</strong>
        </p>
        <p className="franja-motivo" title={motivo}>
          Motivo: {motivo}
        </p>
        <div className="franja-acciones">
          <Link to={`/tenants/${id}`} className="ui-boton ui-boton-secundario">
            Volver a la ficha
          </Link>
          <Boton variante="secundario" onClick={() => setCambiando(true)}>
            Cambiar el motivo
          </Boton>
        </div>
      </div>
      <h1 ref={titulo} tabIndex={-1}>
        {VISTAS.find((v) => v.id === vista)?.etiqueta}
      </h1>
      <nav aria-label="Datos del negocio" className="selector-listas">
        {VISTAS.map((v) => (
          <Chip key={v.id} seleccionado={vista === v.id} onClick={() => setVista(v.id)}>
            {v.etiqueta}
          </Chip>
        ))}
      </nav>
      {vista === "turnos" && <Turnos {...props} />}
      {vista === "clientes" && <Clientes {...props} />}
      {vista === "servicios" && <Servicios {...props} />}
      {vista === "profesionales" && <Profesionales {...props} />}
      {vista === "packs" && <Packs {...props} />}
    </section>
  );
}

interface PropsVista {
  tenantId: string;
  motivo: string;
  alMotivoInvalido: (mensaje: string) => void;
}

interface Fila {
  id: string;
  titulo: string;
  detalle: string;
  derecha?: string;
}

/** Una lista de solo lectura con sus tres estados. Las filas no se tocan. */
function Lista<T>({
  carga,
  recargar,
  vacio,
  fila,
}: {
  carga: Carga<T[]>;
  recargar: () => void;
  vacio: string;
  fila: (dato: T) => Fila;
}): ReactNode {
  // Con el motivo rechazado la pantalla vuelve a pedirlo: hasta entonces no se anuncia un error de la lista.
  if (carga.tipo === "cargando" || (carga.tipo === "error" && carga.codigo === CODIGO_MOTIVO_INVALIDO)) return <EstadoCargando />;
  if (carga.tipo === "error") return <EstadoError mensaje="No pudimos cargar esta lista." alReintentar={recargar} />;
  if (carga.datos.length === 0) return <EstadoVacio titulo={vacio} />;
  return (
    <ul className="filas filas-tarjeta">
      {carga.datos.map(fila).map((f) => (
        <li key={f.id} className="fila-dato">
          <div>
            <span className="fila-titulo">{f.titulo}</span>
            <span className="fila-detalle">{f.detalle}</span>
          </div>
          {f.derecha && <span className="fila-derecha">{f.derecha}</span>}
        </li>
      ))}
    </ul>
  );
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
  const { carga, recargar } = useCargaConMotivo(cargar, alMotivoInvalido);

  function aplicar(e: FormEvent) {
    e.preventDefault();
    if (desde && hasta) setRango({ desde, hasta });
  }

  return (
    <>
      <form className="fila filtros" onSubmit={aplicar}>
        <label>
          Desde
          <input type="date" required value={desde} onChange={(e) => setDesde(e.target.value)} />
        </label>
        <label>
          Hasta
          <input type="date" required value={hasta} onChange={(e) => setHasta(e.target.value)} />
        </label>
        <Boton type="submit" variante="secundario">
          Ver turnos
        </Boton>
      </form>
      <Lista
        carga={carga}
        recargar={recargar}
        vacio="No hay turnos."
        fila={(t) => ({
          id: t.id,
          titulo: `${fechaHora(t.start_at)} · ${t.customer_name}`,
          detalle: `${t.service_name} con ${t.professional_name}`,
          derecha: ESTADOS_TURNO[t.status] ?? t.status,
        })}
      />
    </>
  );
}

function Clientes({ tenantId, motivo, alMotivoInvalido }: PropsVista) {
  const cargar = useCallback(() => impersonarClientes(tenantId, motivo), [tenantId, motivo]);
  const { carga, recargar } = useCargaConMotivo(cargar, alMotivoInvalido);
  return (
    <Lista
      carga={carga}
      recargar={recargar}
      vacio="No hay clientes."
      fila={(c) => ({
        id: c.id,
        titulo: c.deleted_at ? "(anonimizado)" : (c.name ?? "—"),
        detalle: `${c.phone ?? "Sin teléfono"} · ${c.channel === null ? "Sin canal" : (CANALES_CLIENTE[c.channel] ?? c.channel)}`,
      })}
    />
  );
}

function Servicios({ tenantId, motivo, alMotivoInvalido }: PropsVista) {
  const cargar = useCallback(() => impersonarServicios(tenantId, motivo), [tenantId, motivo]);
  const { carga, recargar } = useCargaConMotivo(cargar, alMotivoInvalido);
  return (
    <Lista
      carga={carga}
      recargar={recargar}
      vacio="No hay servicios."
      fila={(s) => ({
        id: s.id,
        titulo: s.name,
        detalle: `${s.duration_minutes} min · ${s.price === null ? "Sin precio" : `$ ${s.price}`}`,
      })}
    />
  );
}

function Profesionales({ tenantId, motivo, alMotivoInvalido }: PropsVista) {
  const cargar = useCallback(() => impersonarProfesionales(tenantId, motivo), [tenantId, motivo]);
  const { carga, recargar } = useCargaConMotivo(cargar, alMotivoInvalido);
  return (
    <Lista
      carga={carga}
      recargar={recargar}
      vacio="No hay profesionales."
      fila={(p) => ({ id: p.id, titulo: p.name, detalle: p.is_active ? "Activo" : "Inactivo" })}
    />
  );
}

/** El pack no trae nombre de cliente ni de servicio: la fila se arma con las sesiones, el pago y el vencimiento. */
function Packs({ tenantId, motivo, alMotivoInvalido }: PropsVista) {
  const cargar = useCallback(() => impersonarPacks(tenantId, motivo), [tenantId, motivo]);
  const { carga, recargar } = useCargaConMotivo(cargar, alMotivoInvalido);
  return (
    <Lista
      carga={carga}
      recargar={recargar}
      vacio="No hay packs."
      fila={(p) => {
        const agotado = p.used_sessions >= p.total_sessions;
        const vence = p.expires_at ? `Vence ${fechaHora(p.expires_at)}` : "Sin vencimiento";
        const pago = `Pago: ${ESTADOS_PAGO[p.payment_status] ?? p.payment_status}`;
        return {
          id: p.id,
          titulo: `${p.used_sessions} de ${p.total_sessions} sesiones usadas`,
          detalle: agotado ? `${pago} · ${vence}` : pago,
          derecha: agotado ? "Agotado" : vence,
        };
      }}
    />
  );
}
