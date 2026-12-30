import { useId, useRef, useState } from "react";
import { guardarAvisos, leerAvisos, type AvisosNegocio, type CambioAvisos, type DestinatarioAvisos } from "../../api/avisos";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { EstadoDeCarga } from "../../compartido/EstadoDeCarga";
import { EstadoVacio } from "../../compartido/ui/Estados";
import { useCarga } from "../../compartido/useCarga";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { VolverAHoy } from "../../compartido/VolverAHoy";
import { usePermiso } from "../../compartido/usePermiso";
import { conEmail, conRecibe, type Preferencia } from "./preferencias";
import { mensajeDeAvisos, type AccionAvisos } from "./mensajes";
import "../../compartido/ajustes.css";
import "./avisos.css";

const borradorDe = (datos: AvisosNegocio): Record<string, Preferencia> =>
  Object.fromEntries(datos.staff.map((p) => [p.id, { recibe: p.recibe_avisos, email: p.canal_email }]));

const etiquetaDe = (p: DestinatarioAvisos, i: number) => p.nombre ?? p.email ?? `Persona ${i + 1}`;

/** Un interruptor: nombre y explicación a la izquierda; el estado, escrito (Sí o No), a la derecha. */
function Interruptor({ nombre, explicacion, etiqueta, activo, deshabilitado, alCambiar }: {
  nombre: string;
  explicacion: string;
  /** Nombre accesible: el visible más la persona. */
  etiqueta: string;
  activo: boolean;
  deshabilitado: boolean;
  alCambiar?: (activo: boolean) => void;
}) {
  const id = useId();
  return (
    <label className="ui-casilla avisos-interruptor">
      <span className="avisos-textos">
        <strong>{nombre}</strong>
        <small id={id}>{explicacion}</small>
      </span>
      <input
        type="checkbox"
        role="switch"
        aria-label={etiqueta}
        aria-describedby={id}
        checked={activo}
        disabled={deshabilitado}
        readOnly={alCambiar === undefined}
        onChange={alCambiar === undefined ? undefined : (e) => alCambiar(e.target.checked)}
      />
      <span className="avisos-estado" aria-hidden="true">
        {activo ? "Sí" : "No"}
      </span>
    </label>
  );
}

function ConfiguracionAvisos({ inicial }: { inicial: AvisosNegocio }) {
  const [datos, setDatos] = useState(inicial);
  const [borrador, setBorrador] = useState(() => borradorDe(inicial));
  const [enCurso, setEnCurso] = useState<AccionAvisos | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const bloqueado = useRef(false);
  const [contenido, enfocar] = useFocoEnError<HTMLDivElement>();

  const emailDisponible = datos.canales.find((c) => c.canal === "email")?.disponible ?? false;
  const cambios: CambioAvisos[] = datos.staff.flatMap((p) => {
    const b = borrador[p.id];
    if (b === undefined || (b.recibe === p.recibe_avisos && b.email === p.canal_email)) return [];
    return [{ staff_id: p.id, recibe_avisos: b.recibe, canal_email: b.email }];
  });
  const hayCambios = cambios.length > 0;
  const ocupado = enCurso !== null;

  async function aplicar(accion: AccionAvisos, pedido: CambioAvisos[], exito: string) {
    if (bloqueado.current) return;
    bloqueado.current = true;
    setEnCurso(accion);
    setError(null);
    setAviso(null);
    try {
      const nuevos = await guardarAvisos(pedido);
      setDatos(nuevos);
      setBorrador(borradorDe(nuevos));
      setAviso(exito);
      enfocar();
    } catch (e) {
      setError(mensajeDeAvisos(e, accion));
      enfocar();
    } finally {
      bloqueado.current = false;
      setEnCurso(null);
    }
  }

  function cambiar(p: DestinatarioAvisos, nueva: (actual: Preferencia) => Preferencia) {
    setAviso(null);
    setBorrador((b) => ({ ...b, [p.id]: nueva(b[p.id] ?? { recibe: p.recibe_avisos, email: p.canal_email }) }));
  }

  return (
    <div ref={contenido}>
      <p>
        Elegí quién del equipo recibe los avisos del negocio (por ejemplo, un turno nuevo para aprobar). Por defecto los
        reciben, por email, el owner y quienes aprueban turnos. El negocio siempre tiene que tener al menos una persona
        que los reciba por email.
      </p>
      <p>WhatsApp todavía no está disponible: por ahora los avisos llegan solo por email.</p>
      {datos.staff.length === 0 && <EstadoVacio titulo="Todavía no hay nadie en el equipo." />}
      <ul className="ajustes-pila avisos-personas">
        {datos.staff.map((p, i) => {
          const etiqueta = etiquetaDe(p, i);
          const b = borrador[p.id] ?? { recibe: p.recibe_avisos, email: p.canal_email };
          return (
            <li className="ajustes-tarjeta avisos-persona" key={p.id}>
              <h2>
                <span>{etiqueta}</span>
                {p.es_yo === true ? " (vos)" : ""}
                {p.nombre === null && p.email !== null && <em> (invitación pendiente)</em>}
              </h2>
              {p.nombre !== null && p.email !== null && <small>{p.email}</small>}
              <div>
                <Interruptor
                  nombre="Recibe avisos"
                  explicacion="Los avisos del negocio, como un turno nuevo para aprobar."
                  etiqueta={`Recibe avisos: ${etiqueta}`}
                  activo={b.recibe}
                  deshabilitado={ocupado}
                  alCambiar={(v) => cambiar(p, () => conRecibe(v))}
                />
                <Interruptor
                  nombre="Email"
                  explicacion="Le llegan por email."
                  etiqueta={`Email: ${etiqueta}`}
                  activo={b.email}
                  deshabilitado={ocupado || !emailDisponible || !b.recibe}
                  alCambiar={(v) => cambiar(p, (a) => conEmail(a, v))}
                />
                <Interruptor
                  nombre="WhatsApp"
                  explicacion="Todavía no está disponible."
                  etiqueta={`WhatsApp: ${etiqueta}`}
                  activo={false}
                  deshabilitado
                />
              </div>
              {p.es_default ? (
                <p>Según el rol (por defecto)</p>
              ) : (
                <>
                  <p>Personalizada</p>
                  <button
                    type="button"
                    className="ajustes-enlace"
                    disabled={ocupado || hayCambios}
                    onClick={() =>
                      void aplicar(
                        "volver_al_default",
                        [{ staff_id: p.id, por_defecto: true }],
                        `${etiqueta} volvió a la configuración por defecto.`,
                      )
                    }
                  >
                    Volver al default: {etiqueta}
                  </button>
                </>
              )}
            </li>
          );
        })}
      </ul>
      {hayCambios && <p>Tenés cambios sin guardar: guardalos o descartalos para poder volver a alguien al default.</p>}
      {error && <p data-resultado tabIndex={-1} role="alert">{error}</p>}
      {aviso && <p data-resultado tabIndex={-1} role="status">{aviso}</p>}
      <div className="ajustes-pila">
        <button
          type="button"
          className="ajustes-guardar"
          disabled={!hayCambios || ocupado}
          onClick={() => void aplicar("guardar", cambios, "Guardado")}
        >
          {enCurso === "guardar" ? "Guardando…" : "Guardar"}
        </button>
        <button type="button" className="ajustes-secundario" disabled={!hayCambios || ocupado} onClick={() => {
            setBorrador(borradorDe(datos));
            enfocar('[role="switch"]:not(:disabled)');
          }}>
          Descartar cambios
        </button>
      </div>
      <AvisoDeCambios hayCambios={hayCambios} />
    </div>
  );
}

function ConPermiso() {
  const { carga, recargar } = useCarga(leerAvisos);
  return (
    <EstadoDeCarga carga={carga} reintentar={recargar}>
      {(datos) => <ConfiguracionAvisos inicial={datos} />}
    </EstadoDeCarga>
  );
}

/** Avisos al negocio: quién del equipo los recibe y por qué canal (requiere `manage_staff`). */
export function PaginaAvisos() {
  const puede = usePermiso("manage_staff");
  return (
    <section className="ajustes">
      <VolverAHoy />
      <h1>Avisos al negocio</h1>
      {puede ? <ConPermiso /> : <p>No tenés permiso para configurar los avisos del negocio.</p>}
    </section>
  );
}
