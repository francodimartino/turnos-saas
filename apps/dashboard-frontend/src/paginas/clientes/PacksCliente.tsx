import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { listarServicios, type Servicio } from "../../api/catalogo";
import { listarPacksDe, type Pack } from "../../api/clientes";
import { asignarPack } from "../../api/turnos";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { erroresDeApi, SIN_ERRORES, type ErroresFormulario } from "../../compartido/errores";
import { localAIso } from "../../compartido/formato";
import { pedirSalida } from "../../compartido/salidas";
import { Hoja } from "../../compartido/ui/Hoja";
import { Talon } from "../../compartido/ui/Talon";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";
import { useSinSaber } from "../../compartido/useSinSaber";
import { errorDeCarga, Esqueleto, FalloDeCarga } from "./estadosClientes";
import { fechaCorta } from "./fechas";
import { useFocoEnElError } from "./useFocoEnElError";

const ORIGEN: Record<string, string> = { manual_grant: "Asignado por el local", purchase: "Compra" };
/** Con más sesiones que estas, los puntos no se leen: se dibuja una barra. */
const MAXIMO_PUNTOS = 20;

const agotado = (p: Pack) => p.used_sessions >= p.total_sessions;
const vencido = (p: Pack) => p.expires_at !== null && new Date(p.expires_at) < new Date();
const terminado = (p: Pack) => agotado(p) || vencido(p);

function TalonDePack({ pack, servicio }: { pack: Pack; servicio: string }) {
  let pie = pack.expires_at ? `vence el ${fechaCorta(pack.expires_at)}` : "sin vencimiento";
  if (agotado(pack)) pie = "Agotado";
  else if (vencido(pack) && pack.expires_at) pie = `Venció el ${fechaCorta(pack.expires_at)}`;
  return (
    <li>
      <Talon
        variante="tarea"
        className={terminado(pack) ? "clientes-pack clientes-pack-terminado" : "clientes-pack"}
        pie={
          <span>
            {ORIGEN[pack.origin] ?? pack.origin} · {pie}
          </span>
        }
      >
        <strong>{servicio}</strong>
        <span className="clientes-cifra">
          {pack.used_sessions} de {pack.total_sessions} usadas
        </span>
        {pack.total_sessions <= MAXIMO_PUNTOS ? (
          <span className="clientes-puntos" aria-hidden="true">
            {Array.from({ length: pack.total_sessions }, (_, i) => (
              <span key={i} data-usada={i < pack.used_sessions} />
            ))}
          </span>
        ) : (
          <progress
            className="clientes-barra"
            aria-label={`Sesiones usadas de ${servicio}`}
            max={pack.total_sessions}
            value={pack.used_sessions}
          />
        )}
      </Talon>
    </li>
  );
}

interface PropsAsignar {
  clienteId: string;
  nombre: string;
  servicios: readonly Servicio[];
  alAsignar: () => void;
  alCerrar: () => void;
  /** No se sabe si el pack quedó: hay que volver a pedirlos. */
  alDudar: () => void;
}

function AsignarPack({ clienteId, nombre, servicios, alAsignar, alCerrar, alDudar }: PropsAsignar) {
  const duda = useSinSaber();
  const [servicioId, setServicioId] = useState("");
  const [sesiones, setSesiones] = useState("");
  const [vence, setVence] = useState("");
  const [errores, setErrores] = useState<ErroresFormulario>(SIN_ERRORES);
  const [guardando, setGuardando] = useState(false);
  const formulario = useFocoEnElError<HTMLFormElement>(errores);

  const hayCambios = servicioId !== "" || sesiones !== "" || vence !== "";

  async function enviar(e: FormEvent) {
    e.preventDefault();
    const total = Number(sesiones);
    const faltantes: Record<string, string> = {};
    if (!servicioId) faltantes["service_id"] = "Elegí un servicio.";
    if (!Number.isInteger(total) || total < 1) faltantes["total_sessions"] = "Poné cuántas sesiones.";
    if (Object.keys(faltantes).length > 0) {
      setErrores({ campos: faltantes, general: null });
      return;
    }
    setGuardando(true);
    setErrores(SIN_ERRORES);
    try {
      await asignarPack({
        end_customer_id: clienteId,
        service_id: servicioId,
        total_sessions: total,
        ...(vence ? { expires_at: localAIso(vence) } : {}),
      });
      alAsignar();
    } catch (err) {
      if (!duda.preguntar(err, () => listarPacksDe(clienteId), alDudar)) setErrores(erroresDeApi(err));
      setGuardando(false);
    }
  }

  return (
    <>
      <AvisoDeCambios hayCambios={hayCambios} />
      {duda.hoja}
      <Hoja titulo="Asignar pack" textoCerrar="Volver" alCerrar={() => pedirSalida(alCerrar)} bloqueada={guardando}>
        <div className="clientes-en-hoja">
          <form ref={formulario} className="clientes-formulario" aria-label="Asignar pack" onSubmit={(e) => void enviar(e)} noValidate>
            <Campo etiqueta="Cliente">{(a) => <input {...a} value={nombre} readOnly />}</Campo>
            <Campo etiqueta="Servicio" error={errores.campos["service_id"]}>
              {(a) => (
                <select {...a} value={servicioId} onChange={(e) => setServicioId(e.target.value)}>
                  <option value="">Elegí un servicio</option>
                  {servicios.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              )}
            </Campo>
            <Campo etiqueta="Cantidad de sesiones" error={errores.campos["total_sessions"]}>
              {(a) => <input {...a} type="number" min={1} value={sesiones} onChange={(e) => setSesiones(e.target.value)} />}
            </Campo>
            <Campo etiqueta="Vence (opcional)" error={errores.campos["expires_at"]}>
              {(a) => <input {...a} type="datetime-local" value={vence} onChange={(e) => setVence(e.target.value)} />}
            </Campo>
            {errores.general && <p role="alert">{errores.general}</p>}
            <button type="submit" className="clientes-primario" disabled={guardando}>
              {guardando ? "Guardando…" : "Asignar pack"}
            </button>
          </form>
        </div>
      </Hoja>
    </>
  );
}

/** Los packs de sesiones de una persona y la asignación manual (sin cobro). */
export function PacksCliente({ clienteId, nombre }: { clienteId: string; nombre: string }) {
  const puedeAsignar = usePermiso("approve_bookings");
  const cargar = useCallback(async () => {
    try {
      const [packs, servicios] = await Promise.all([listarPacksDe(clienteId), listarServicios()]);
      return { packs, servicios };
    } catch (e) {
      throw errorDeCarga(e, "los packs");
    }
  }, [clienteId]);
  const { carga, recargar } = useCarga(cargar);
  const [asignando, setAsignando] = useState(false);
  const [asignado, setAsignado] = useState(false);
  // El foco va a la confirmación: el botón que abrió la hoja puede desaparecer al volver a pedir los packs.
  const confirmacion = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (asignado) confirmacion.current?.focus();
  }, [asignado]);

  return (
    <section className="clientes-packs" aria-label="Packs">
      <div className="clientes-titulo">
        <h3>Packs</h3>
        {puedeAsignar && carga.estado === "lista" && (
          <button
            type="button"
            className="clientes-contorno"
            onClick={() => {
              setAsignado(false);
              setAsignando(true);
            }}
          >
            Asignar pack
          </button>
        )}
      </div>
      {asignado && (
        <p ref={confirmacion} className="clientes-confirmacion" role="status" tabIndex={-1}>
          Pack asignado.
        </p>
      )}
      {carga.estado === "cargando" && <Esqueleto que="los packs" filas={1} />}
      {carga.estado === "error" && <FalloDeCarga mensaje={carga.mensaje} reintentar={recargar} />}
      {carga.estado === "lista" &&
        (carga.datos.packs.length === 0 ? (
          <p>Todavía no hay packs.</p>
        ) : (
          <ul className="clientes-talones">
            {[...carga.datos.packs]
              .sort((a, b) => Number(terminado(a)) - Number(terminado(b)))
              .map((p) => (
                <TalonDePack
                  key={p.id}
                  pack={p}
                  servicio={carga.datos.servicios.find((s) => s.id === p.service_id)?.name ?? "Servicio"}
                />
              ))}
          </ul>
        ))}
      {asignando && carga.estado === "lista" && (
        <AsignarPack
          clienteId={clienteId}
          nombre={nombre}
          servicios={carga.datos.servicios.filter((s) => s.is_active)}
          alAsignar={() => {
            setAsignando(false);
            setAsignado(true);
            recargar();
          }}
          alCerrar={() => setAsignando(false)}
          alDudar={() => {
            setAsignando(false);
            recargar();
          }}
        />
      )}
    </section>
  );
}
