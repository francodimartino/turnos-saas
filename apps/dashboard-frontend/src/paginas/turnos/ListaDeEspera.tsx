import { useCallback, useEffect, useRef, useState } from "react";
import { darDeBajaDeEspera, LIMITE_ESPERA, listarEspera, type PedidoEnEspera } from "../../api/agenda";
import { ErrorApi } from "../../api/cliente";
import { HojaDePregunta } from "../../compartido/AvisoDeCambios";
import { erroresDeApi } from "../../compartido/errores";
import { NoSabemosSiSeGuardo } from "../../compartido/NoSabemosSiSeGuardo";
import { TrasUnMomento } from "../../compartido/TrasUnMomento";
import { diaCorto, tituloDia } from "../../compartido/turnos/fechas";
import { Boton } from "../../compartido/ui/Boton";
import { EstadoCargando } from "../../compartido/ui/Estados";
import { Hoja } from "../../compartido/ui/Hoja";
import { useCarga } from "../../compartido/useCarga";

const FRANJAS: Record<string, string> = { manana: "Mañana", tarde: "Tarde", cualquiera: "A cualquier hora" };

const nombreDe = (p: PedidoEnEspera) => p.customer_name ?? "Sin nombre";

interface Props {
  puedeGestionar: boolean;
  /** Se dio de baja (o pudo haberse dado): la agenda cuenta otra cantidad. */
  alCambiar: () => void;
  alCerrar: () => void;
}

/** Quién está en lista de espera, de hoy en adelante, y la baja de un pedido. */
export function ListaDeEspera({ puedeGestionar, alCambiar, alCerrar }: Props) {
  const cargar = useCallback(() => listarEspera(), []);
  const { carga, recargar } = useCarga(cargar);
  const [preguntando, setPreguntando] = useState<PedidoEnEspera | null>(null);
  const [enCurso, setEnCurso] = useState<string | null>(null);
  const [dadosDeBaja, setDadosDeBaja] = useState<ReadonlySet<string>>(() => new Set());
  const [hecho, setHecho] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sinSaber, setSinSaber] = useState(false);
  const tomado = useRef(false);
  const estado = useRef<HTMLParagraphElement>(null);
  const fallo = useRef<HTMLParagraphElement>(null);
  const [enfocarEstado, setEnfocarEstado] = useState(0);
  useEffect(() => {
    // Con un error el estado queda vacío (y oculto): el foco va a lo que dice qué pasó.
    if (enfocarEstado > 0) (fallo.current ?? estado.current)?.focus();
  }, [enfocarEstado]);

  async function darDeBaja(p: PedidoEnEspera) {
    if (tomado.current) return;
    tomado.current = true;
    setEnCurso(p.id);
    setError(null);
    setHecho("");
    try {
      await darDeBajaDeEspera(p.id);
      setDadosDeBaja((antes) => new Set(antes).add(p.id));
      setHecho("Listo, lo diste de baja.");
    } catch (e) {
      // Pudo haberse dado de baja: antes de tocar nada se mira cómo quedó.
      if (!(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500) {
        setSinSaber(true);
        return;
      }
      setError(`${nombreDe(p)}: ${erroresDeApi(e).general ?? "No se pudo completar la operación"}`);
      recargar();
    } finally {
      tomado.current = false;
      setEnCurso(null);
    }
    terminar();
  }

  function terminar() {
    setPreguntando(null);
    setEnfocarEstado((n) => n + 1);
    alCambiar();
  }

  const todos = carga.estado === "lista" ? carga.datos : [];
  const pedidos = todos.filter((p) => !dadosDeBaja.has(p.id));
  const ocupado = enCurso !== null;

  return (
    <Hoja titulo="Lista de espera" alCerrar={alCerrar} bloqueada={ocupado}>
      <div className="espera">
        <p ref={estado} className="espera-estado" role="status" tabIndex={-1}>
          {hecho}
        </p>
        {error && (
          <p ref={fallo} role="alert" tabIndex={-1}>
            {error}
          </p>
        )}
        {carga.estado === "cargando" && (
          <TrasUnMomento>
            <EstadoCargando />
          </TrasUnMomento>
        )}
        {carga.estado === "error" && (
          <div className="espera-fallo">
            <p role="alert">No pudimos cargar la lista de espera.</p>
            <Boton variante="contorno" onClick={recargar}>
              Reintentar
            </Boton>
          </div>
        )}
        {carga.estado === "lista" && pedidos.length === 0 && <p>No hay nadie en lista de espera.</p>}
        {todos.length >= LIMITE_ESPERA && <p>Se muestran los primeros {LIMITE_ESPERA} pedidos.</p>}
        <ul className="espera-lista">
          {pedidos.map((p) => (
            <li key={p.id}>
              <p className="espera-nombre">{nombreDe(p)}</p>
              <p>
                {p.service_name} · {p.professional_name ? `con ${p.professional_name}` : "con cualquiera"}
              </p>
              <p>
                {diaCorto(p.dia)} · {FRANJAS[p.franja] ?? p.franja}
              </p>
              {p.customer_phone && <p>{p.customer_phone}</p>}
              {puedeGestionar && (
                <Boton
                  variante="enlace"
                  disabled={ocupado}
                  aria-label={`Dar de baja el pedido de ${nombreDe(p)} del ${diaCorto(p.dia)}`}
                  onClick={() => {
                    setError(null);
                    setHecho("");
                    setPreguntando(p);
                  }}
                >
                  Dar de baja
                </Boton>
              )}
            </li>
          ))}
        </ul>
      </div>
      {preguntando && !sinSaber && (
        <HojaDePregunta
          titulo={`¿Dar de baja a ${nombreDe(preguntando)}?`}
          confirmar={enCurso === null ? "Sí, dar de baja" : "Dando de baja…"}
          volver="Volver"
          ocupado={ocupado}
          seguir={() => setPreguntando(null)}
          salir={() => void darDeBaja(preguntando)}
        >
          <p>Se borra su pedido para el {tituloDia(preguntando.dia).toLowerCase()}. No le avisamos.</p>
        </HojaDePregunta>
      )}
      {sinSaber && (
        <NoSabemosSiSeGuardo
          alVer={listarEspera}
          alVisto={() => {
            setSinSaber(false);
            recargar();
            terminar();
          }}
        />
      )}
    </Hoja>
  );
}
