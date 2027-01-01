import { useEffect, useRef, useState, type FormEvent } from "react";
import { ErrorApi } from "../../api/cliente";
import {
  anticiparUnion,
  detalleCliente,
  LIMITE_CLIENTES,
  listarClientes,
  listarPacksDe,
  unirClientes,
  type Cliente,
  type ClienteListado,
  type ResultadoUnion,
  type UnionAnticipada,
} from "../../api/clientes";
import { NoSabemosSiSeGuardo } from "../../compartido/NoSabemosSiSeGuardo";
import { Hoja } from "../../compartido/ui/Hoja";
import { usePasoDeHoja } from "../../compartido/ui/pasoDeHoja";
import { fallaAlGuardar } from "../../compartido/errores";
import { formatearTelefono, textoDeBusqueda } from "./telefono";

interface Props {
  /** La ficha abierta: queda ella salvo que se elija la otra. */
  cliente: Cliente;
  alUnir: (resultado: ResultadoUnion) => void;
  /** Tras un intento sin respuesta: hay que volver a pedir la ficha y la lista. */
  alDudar: () => void;
  /**
   * Abierta desde otro lado, sin botón propio: ya con la otra ficha elegida o, si no se la conoce, en el buscador.
   */
  desde?: { otra: Ficha | null };
  alCerrar?: (unidas: boolean) => void;
}

const EN_CONFLICTO =
  "Las dos fichas tienen una cuenta distinta del mismo canal (por ejemplo, dos cuentas de Telegram o dos emails verificados). No se pueden unir sin decidir antes cuál es de la persona.";

/** Mensaje de un rechazo según el código del backend: nunca se muestra el texto que mande el servidor. */
export function mensajeDeUnion(e: unknown): string {
  if (!(e instanceof ErrorApi)) return "No se pudo unir las fichas. Probá de nuevo.";
  switch (e.codigo) {
    case "union_misma_ficha":
      return "No se puede unir una ficha consigo misma: elegí otra.";
    case "cliente_anonimizado":
      return "Una de las fichas ya fue anonimizada y no se puede unir.";
    case "canal_en_conflicto":
      return EN_CONFLICTO;
    case "email_cambiado":
      return "El email cambió mientras lo mirabas. Revisalo antes de unir.";
    case "notas_demasiado_largas":
      return "Las notas de las dos fichas no entran juntas (hasta 1000 caracteres). Acortá las de una y volvé a unirlas: todavía no se unió nada.";
    case "cliente_no_encontrado":
      return "No encontramos una de las fichas. Es posible que ya no exista: actualizá la lista.";
    default:
      return e.estado === 403 ? "No tenés permiso para unir fichas." : "No se pudo unir las fichas. Probá de nuevo.";
  }
}

/** Fallo al buscar la otra ficha (todavía no se intentó unir nada). */
export function mensajeDeBusqueda(e: unknown): string {
  if (e instanceof ErrorApi && e.estado === 403) return "No tenés permiso para ver los clientes.";
  return "No se pudo buscar las fichas. Probá de nuevo.";
}

/** Fallo al preguntar con qué email quedaría (todavía no se intentó unir nada). */
export function mensajeDeAnticipo(e: unknown): string {
  if (e instanceof ErrorApi && ["cliente_anonimizado", "cliente_no_encontrado"].includes(e.codigo ?? "")) {
    return mensajeDeUnion(e);
  }
  return "No pudimos ver con qué email se va a entrar. Probá de nuevo.";
}

function nombre(c: Pick<ClienteListado, "name">): string {
  return c.name ?? "Sin nombre";
}

function datosDeContacto(c: Pick<ClienteListado, "phone" | "email">): string {
  return [c.phone && formatearTelefono(c.phone), c.email].filter((x): x is string => x !== null && x !== "").join(" · ") || "sin teléfono ni email";
}

/** La ficha tal como está, con sus visitas y packs, para comparar. `null`: no se pudo leer. */
interface Resumen {
  ficha: Ficha | null;
  visitas: number | null;
  packs: number | null;
}

async function resumenDe(id: string): Promise<Resumen> {
  const [ficha, packs] = await Promise.allSettled([detalleCliente(id), listarPacksDe(id)]);
  return {
    ficha: ficha.status === "fulfilled" ? ficha.value : null,
    visitas: ficha.status === "fulfilled" && typeof ficha.value.visitas === "number" ? ficha.value.visitas : null,
    packs: packs.status === "fulfilled" && Array.isArray(packs.value) ? packs.value.length : null,
  };
}

function textoDeResumen(r: Resumen | undefined): string {
  if (!r) return "";
  const partes: string[] = [];
  if (r.visitas !== null) partes.push(`${r.visitas} ${r.visitas === 1 ? "visita" : "visitas"}`);
  if (r.packs !== null && r.packs > 0) partes.push(`${r.packs} ${r.packs === 1 ? "pack" : "packs"}`);
  return partes.join(" · ");
}

type Ficha = Pick<ClienteListado, "id" | "name" | "phone" | "email">;

/** Lo que el servidor anticipa para la ficha elegida. */
type Acceso =
  | { para: string; revision: number; que: "listo"; union: UnionAnticipada }
  | { para: string; revision: number; que: "fallo"; error: unknown };

/** El segundo paso: elegir qué ficha queda, ver con qué email se va a entrar y confirmar. */
function ElegirCualQueda({
  actual,
  otra,
  trabajando,
  error,
  revision,
  alElegir,
  alUnir,
  alVolver,
}: {
  actual: Ficha;
  otra: Ficha;
  trabajando: boolean;
  error: string | null;
  /** Cambia cuando el servidor avisa que el email mostrado ya no es el que queda: hay que volver a pedirlo. */
  revision: number;
  alElegir: () => void;
  alUnir: (queda: Ficha, seVa: Ficha, email: string | null) => void;
  alVolver: () => void;
}) {
  // Nada marcado al abrir: cuál queda lo decide quien está mirando.
  const [quedaId, setQuedaId] = useState<string | null>(null);
  const [pedidos, setPedidos] = useState<{ revision: number; de: Record<string, Resumen> } | null>(null);
  const [acceso, setAcceso] = useState<Acceso | null>(null);
  const [intento, setIntento] = useState(0);
  usePasoDeHoja(true, alVolver);

  useEffect(() => {
    let vigente = true;
    void Promise.all([resumenDe(actual.id), resumenDe(otra.id)]).then(([a, o]) => {
      if (vigente) setPedidos({ revision, de: { [actual.id]: a, [otra.id]: o } });
    });
    return () => {
      vigente = false;
    };
  }, [actual.id, otra.id, revision]);

  useEffect(() => {
    if (quedaId === null) return;
    let vigente = true;
    anticiparUnion(quedaId, quedaId === actual.id ? otra.id : actual.id).then(
      (union) => {
        if (vigente) setAcceso({ para: quedaId, revision, que: "listo", union });
      },
      (e: unknown) => {
        if (vigente) setAcceso({ para: quedaId, revision, que: "fallo", error: e });
      },
    );
    return () => {
      vigente = false;
    };
  }, [quedaId, intento, revision, actual.id, otra.id]);

  // Lo anticipado para otra elección, o antes del último cambio de email, no se muestra ni habilita nada.
  const sabido = acceso?.para === quedaId && acceso.revision === revision ? acceso : null;
  const union = sabido?.que === "listo" ? sabido.union : null;
  const sePuede = union !== null && !union.en_conflicto;
  // Tras un cambio de email, lo pedido antes deja de valer.
  const resumenes = pedidos?.revision === revision ? pedidos.de : null;

  /** El renglón de una ficha. Tras un cambio de email solo se muestra el que se volvió a leer, nunca el de antes. */
  function renglon(f: Ficha) {
    const leida = resumenes?.[f.id]?.ficha;
    const vista = revision === 0 ? f : leida;
    return {
      nombre: nombre(leida ?? f),
      datos: [vista && (vista.email || "Sin email"), textoDeResumen(resumenes?.[f.id])].filter(Boolean).join(" · "),
    };
  }

  return (
    <div className="clientes-formulario" role="group" aria-label="Confirmar unión de fichas">
      <fieldset className="clientes-opciones" disabled={trabajando}>
        <legend className="ui-solo-lectores">Ficha que queda</legend>
        {[actual, otra].map((f) => {
          const { nombre: titulo, datos } = renglon(f);
          return (
            <label key={f.id} className="clientes-opcion opcion" data-elegida={f.id === quedaId}>
              <input
                type="radio"
                name="ficha-que-queda"
                checked={f.id === quedaId}
                onChange={() => {
                  setAcceso(null);
                  setQuedaId(f.id);
                  alElegir();
                }}
              />
              <span>
                <strong>{titulo}</strong>
                <span>{datos}</span>
              </span>
            </label>
          );
        })}
      </fieldset>
      {resumenes === null && <p role="status">Cargando las visitas y los packs…</p>}
      {resumenes !== null && Object.values(resumenes).some((r) => r.visitas === null || r.packs === null) && (
        <p role="status">No pudimos cargar todas las visitas y los packs.</p>
      )}
      {quedaId !== null && sabido === null && <p role="status">Buscando con qué email se va a entrar…</p>}
      {/* La región está desde antes de que llegue el email: así el lector de pantalla lo anuncia. */}
      <div role="status">
        {sePuede && union.email !== null && (
          <p className="clientes-acceso">
            Con este email se van a ver los turnos y los datos de las dos <strong>{union.email}</strong>
          </p>
        )}
      </div>
      {union?.en_conflicto && <p role="alert">{EN_CONFLICTO}</p>}
      {sabido?.que === "fallo" && (
        <>
          <p role="alert">{mensajeDeAnticipo(sabido.error)}</p>
          <button
            type="button"
            className="clientes-contorno"
            onClick={() => {
              setAcceso(null);
              setIntento((n) => n + 1);
            }}
          >
            Reintentar
          </button>
        </>
      )}
      <p className="clientes-sin-vuelta">No se puede deshacer.</p>
      {error && <p role="alert">{error}</p>}
      <button type="button" className="clientes-primario" disabled={trabajando} onClick={alVolver}>
        Volver
      </button>
      <button
        type="button"
        className="clientes-contorno"
        disabled={trabajando || !sePuede}
        onClick={() => {
          if (!union) return;
          if (quedaId === actual.id) alUnir(actual, otra, union.email);
          else alUnir(otra, actual, union.email);
        }}
      >
        {trabajando ? "Uniendo…" : "Unir fichas"}
      </button>
    </div>
  );
}

/** Unir dos fichas de la misma persona: busca la otra, explica qué ficha queda y pide confirmación expresa. */
export function UnirCliente({ cliente, alUnir, alDudar, desde, alCerrar }: Props) {
  const [abierto, setAbierto] = useState(desde !== undefined);
  const [sinSaber, setSinSaber] = useState(false);
  // Cerrar la hoja abandona la búsqueda en curso: su respuesta ya no se muestra.
  const busqueda = useRef(0);
  const [escrito, setEscrito] = useState("");
  const [resultados, setResultados] = useState<ClienteListado[] | null>(null);
  const [truncado, setTruncado] = useState(false);
  const [elegido, setElegido] = useState<Ficha | null>(desde?.otra ?? null);
  const [trabajando, setTrabajando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);

  function cerrar(unidas = false) {
    busqueda.current += 1;
    setTrabajando(false);
    setAbierto(false);
    setEscrito("");
    setResultados(null);
    setTruncado(false);
    setElegido(null);
    setError(null);
    setRevision(0);
    alCerrar?.(unidas);
  }

  async function buscar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setTrabajando(true);
    const pedido = ++busqueda.current;
    try {
      const { clientes } = await listarClientes(textoDeBusqueda(escrito), 0);
      if (pedido !== busqueda.current) return;
      setTruncado(clientes.length >= LIMITE_CLIENTES);
      setResultados(clientes.filter((c) => c.id !== cliente.id && !c.sin_cliente_identificable));
    } catch (err) {
      if (pedido !== busqueda.current) return;
      setResultados(null);
      setError(mensajeDeBusqueda(err));
    }
    setTrabajando(false);
  }

  async function confirmar(queda: Ficha, seVa: Ficha, email: string | null) {
    setTrabajando(true);
    setError(null);
    try {
      const r = await unirClientes(queda.id, seVa.id, email);
      cerrar(true);
      alUnir(r);
    } catch (err) {
      if (fallaAlGuardar(err)) setSinSaber(true);
      else {
        if (err instanceof ErrorApi && err.codigo === "email_cambiado") setRevision((n) => n + 1);
        setError(mensajeDeUnion(err));
      }
    }
    setTrabajando(false);
  }

  return (
    <>
      {!desde && (
        <button type="button" className="clientes-enlace" onClick={() => setAbierto(true)}>
          Unir con otra ficha
        </button>
      )}
      {abierto && (
        <Hoja
          titulo={elegido ? "¿Cuál ficha queda?" : "¿Con cuál la unís?"}
          alCerrar={() => cerrar()}
          // Con la unión en curso no se puede salir; una búsqueda sí se puede abandonar.
          bloqueada={trabajando && elegido !== null}
        >
          <div className="clientes-en-hoja">
            {elegido ? (
              <ElegirCualQueda
                actual={cliente}
                otra={elegido}
                trabajando={trabajando}
                error={error}
                revision={revision}
                alElegir={() => setError(null)}
                alUnir={(queda, seVa, email) => void confirmar(queda, seVa, email)}
                alVolver={() => cerrar()}
              />
            ) : (
              <>
                <form className="clientes-formulario" role="search" onSubmit={(e) => void buscar(e)}>
                  <div className="campo">
                    <label htmlFor="buscar-otra-ficha">Buscar la otra ficha por nombre o teléfono</label>
                    <input
                      id="buscar-otra-ficha"
                      value={escrito}
                      maxLength={100}
                      onChange={(e) => setEscrito(e.target.value)}
                    />
                  </div>
                  <button type="submit" className="clientes-primario" disabled={trabajando}>
                    {trabajando ? "Buscando…" : "Buscar ficha"}
                  </button>
                </form>
                {error && <p role="alert">{error}</p>}
                {truncado && (
                  <p role="status">
                    Hay muchos resultados y solo se muestran los primeros: afiná la búsqueda para encontrar la ficha.
                  </p>
                )}
                {resultados !== null &&
                  (resultados.length === 0 ? (
                    <p>No se encontraron otras fichas con esa búsqueda.</p>
                  ) : (
                    <ul className="clientes-lista" aria-label="Otras fichas">
                      {resultados.map((c) => (
                        <li key={c.id}>
                          <button
                            type="button"
                            className="clientes-fila"
                            aria-label={`Elegir a ${nombre(c)}`}
                            aria-describedby={`otra-ficha-${c.id}`}
                            onClick={() => {
                              setError(null);
                              setElegido(c);
                            }}
                          >
                            <span className="clientes-datos">
                              <strong>{nombre(c)}</strong>
                              <span id={`otra-ficha-${c.id}`}>{datosDeContacto(c)}</span>
                            </span>
                            <span aria-hidden="true">›</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  ))}
              </>
            )}
          </div>
        </Hoja>
      )}
      {sinSaber && (
        <NoSabemosSiSeGuardo
          alVer={() => detalleCliente(cliente.id)}
          alVisto={() => {
            setSinSaber(false);
            cerrar();
            alDudar();
          }}
        />
      )}
    </>
  );
}
