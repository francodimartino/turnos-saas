import { useCallback, useEffect, useRef, useState } from "react";
import { darDeBajaDeEspera, LIMITE_ESPERA, listarEspera, type PedidoEnEspera } from "../../api/agenda";
import { ErrorApi } from "../../api/cliente";
import { erroresDeApi } from "../../compartido/errores";
import { TrasUnMomento } from "../../compartido/TrasUnMomento";
import { diaCorto } from "../../compartido/turnos/fechas";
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
  const [preguntando, setPreguntando] = useState<string | null>(null);
  const [enCurso, setEnCurso] = useState<string | null>(null);
  const [dadosDeBaja, setDadosDeBaja] = useState<ReadonlySet<string>>(() => new Set());
  const [hecho, setHecho] = useState("");
  const [error, setError] = useState<string | null>(null);
  const tomado = useRef(false);
  const caja = useRef<HTMLDivElement>(null);
  const pregunta = useRef<HTMLParagraphElement>(null);
  const estado = useRef<HTMLParagraphElement>(null);
  const fallo = useRef<HTMLParagraphElement>(null);
  const [enfocarEstado, setEnfocarEstado] = useState(0);
  // Al volver de la pregunta, el foco vuelve al botón que la abrió.
  const volverA = useRef<string | null>(null);

  useEffect(() => {
    if (preguntando !== null) pregunta.current?.focus();
    else if (volverA.current !== null) {
      caja.current?.querySelector<HTMLElement>(`[data-pedido="${volverA.current}"]`)?.focus();
      volverA.current = null;
    }
  }, [preguntando]);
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
      setHecho(`Diste de baja el pedido de ${nombreDe(p)}.`);
    } catch (e) {
      const incierto = !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500;
      const mensaje = incierto
        ? "No pudimos confirmar si se dio de baja."
        : (erroresDeApi(e).general ?? "No se pudo completar la operación");
      setError(`${nombreDe(p)}: ${mensaje}`);
      recargar();
    } finally {
      tomado.current = false;
      setEnCurso(null);
      setPreguntando(null);
      setEnfocarEstado((n) => n + 1);
      alCambiar();
    }
  }

  const todos = carga.estado === "lista" ? carga.datos : [];
  const pedidos = todos.filter((p) => !dadosDeBaja.has(p.id));
  const ocupado = enCurso !== null;

  return (
    <Hoja titulo="Lista de espera" alCerrar={alCerrar} bloqueada={ocupado}>
      <div ref={caja} className="espera">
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
              {puedeGestionar && preguntando !== p.id && (
                <Boton
                  variante="enlace"
                  data-pedido={p.id}
                  disabled={ocupado}
                  aria-label={`Dar de baja el pedido de ${nombreDe(p)} del ${diaCorto(p.dia)}`}
                  onClick={() => {
                    setError(null);
                    setHecho("");
                    setPreguntando(p.id);
                  }}
                >
                  Dar de baja
                </Boton>
              )}
              {preguntando === p.id && (
                <div className="espera-pregunta" role="group" aria-label={`¿Dar de baja el pedido de ${nombreDe(p)}?`}>
                  <p ref={pregunta} tabIndex={-1}>
                    ¿Dar de baja el pedido de {nombreDe(p)}?
                  </p>
                  <Boton disabled={ocupado} onClick={() => void darDeBaja(p)}>
                    {enCurso === p.id ? "Dando de baja…" : "Sí, dar de baja"}
                  </Boton>
                  <Boton
                    variante="contorno"
                    disabled={ocupado}
                    onClick={() => {
                      volverA.current = p.id;
                      setPreguntando(null);
                    }}
                  >
                    Volver
                  </Boton>
                </div>
              )}
            </li>
          ))}
        </ul>
      </div>
    </Hoja>
  );
}
