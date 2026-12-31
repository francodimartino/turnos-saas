import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ErrorApi } from "../api/cliente";
import { detalleCliente, modificarCliente } from "../api/clientes";
import { contarCambiosDeNegocio } from "../api/negocioActivo";
import { personaActiva } from "../api/personaActiva";
import { AvisoDeCambios } from "./AvisoDeCambios";
import { erroresDeApi } from "./errores";
import { NoSabemosSiSeGuardo, TEXTO_SIN_SABER, TITULO_SIN_SABER } from "./NoSabemosSiSeGuardo";
import { Boton } from "./ui/Boton";
import "./notas.css";

/** El tope de la base. */
export const LARGO_DE_NOTAS = 1000;

const normal = (notas: string | null) => (notas ?? "").trim();

const NO_SE_GUARDARON = "No se guardaron. Probá de nuevo.";
const CAMBIADAS_POR_OTRO = "no se guardaron, porque alguien más las cambió.";

type Estado =
  | { tipo: "quieto" | "guardando" | "guardado" }
  /** Se mandaron y no llegó respuesta. */
  | { tipo: "sin_saber"; mandado: string }
  | { tipo: "fallo"; mensaje: string }
  | { tipo: "conflicto"; guardadas: string };

interface Props {
  clienteId: string;
  nombre: string;
  /** Las notas como las trajo el servidor. */
  notas: string | null;
  puedeEditar: boolean;
  /** No se guardó y esto ya no está en pantalla para decirlo. */
  alFallarAfuera?: (mensaje: string) => void;
  alEditar?: () => void;
  /** Empieza o termina un choque con lo que guardó otra persona: quien las muestra esconde sus demás acciones. */
  alChocar?: (hayChoque: boolean) => void;
}

/**
 * Las notas internas de una ficha. Se guardan al salir del campo y nunca pisan lo que escribió otra persona: antes de
 * guardar se vuelve a leer la ficha y, si cambió desde que se abrió, se muestran las dos y se elige. Sin elegir no se
 * guarda nada, y cerrar pregunta antes de descartar lo escrito.
 */
export function NotasInternas({ clienteId, nombre, notas, puedeEditar, alFallarAfuera, alEditar, alChocar }: Props) {
  const [texto, setTexto] = useState(notas ?? "");
  const [base, setBase] = useState(notas ?? "");
  const [estado, setEstado] = useState<Estado>({ tipo: "quieto" });
  const textoActual = useRef(texto);
  const baseActual = useRef(base);
  const cola = useRef(Promise.resolve());
  const montado = useRef(true);
  // Lo escrito es de quien abrió las notas, en ese negocio: si cambió cualquiera de los dos, se descarta sin mandar nada.
  const [deQuien] = useState(() => ({ persona: personaActiva(), negocio: contarCambiosDeNegocio() }));
  const cambioQuien = useCallback(
    () => personaActiva() !== deQuien.persona || contarCambiosDeNegocio() !== deQuien.negocio,
    [deQuien],
  );
  const afuera = useRef(alFallarAfuera);
  const campo = useRef<HTMLTextAreaElement>(null);
  const id = useId();
  // Con un choque sin resolver (acá queda lo que guardó la otra persona) o sin saber si se guardó, nada se manda
  // solo. Son referencias: valen al instante.
  const enChoque = useRef<string | null>(null);
  const sinSaber = useRef(false);
  /** Lo que se leyó al querer ver cómo quedó. */
  const leidas = useRef<string | null | undefined>(undefined);
  const seccion = useRef<HTMLElement>(null);

  useEffect(() => {
    afuera.current = alFallarAfuera;
  });

  const escribir = (valor: string) => {
    textoActual.current = valor;
    setTexto(valor);
  };
  const fijarBase = (valor: string) => {
    baseActual.current = valor;
    setBase(valor);
  };

  // Si la ficha se vuelve a pedir y no hay nada escrito sin guardar, se muestra lo nuevo.
  useEffect(() => {
    if (textoActual.current !== baseActual.current) return;
    escribir(notas ?? "");
    fijarBase(notas ?? "");
  }, [notas]);

  const guardar = useCallback(async () => {
    const mio = textoActual.current;
    if (enChoque.current !== null || sinSaber.current) return;
    if (normal(mio) === normal(baseActual.current) || cambioQuien()) return;
    const avisar = (mensaje: string, nuevo: Estado) => {
      if (montado.current) setEstado(nuevo);
      else afuera.current?.(`Notas de ${nombre}: ${mensaje}`);
    };
    if (montado.current) setEstado({ tipo: "guardando" });
    let mandado = false;
    try {
      const guardadas = (await detalleCliente(clienteId)).notas;
      if (normal(guardadas) !== normal(baseActual.current) && normal(guardadas) !== normal(mio)) {
        if (montado.current) enChoque.current = guardadas ?? "";
        avisar(CAMBIADAS_POR_OTRO, { tipo: "conflicto", guardadas: guardadas ?? "" });
        return;
      }
      if (cambioQuien()) return;
      mandado = true;
      await modificarCliente(clienteId, { notas: normal(mio) === "" ? null : mio });
      fijarBase(mio);
      if (montado.current) setEstado({ tipo: "guardado" });
    } catch (e) {
      const incierto = !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500;
      if (incierto && mandado) {
        sinSaber.current = montado.current;
        avisar(`${TITULO_SIN_SABER} ${TEXTO_SIN_SABER}`, { tipo: "sin_saber", mandado: mio });
        return;
      }
      const mensaje = incierto ? NO_SE_GUARDARON : (erroresDeApi(e).general ?? "No se pudo completar la operación");
      avisar(mensaje, { tipo: "fallo", mensaje });
    }
  }, [clienteId, nombre, cambioQuien]);

  const encolar = useCallback(() => {
    cola.current = cola.current.then(guardar);
  }, [guardar]);

  // Cerrar la hoja con Escape no dispara `blur`: lo escrito se guarda al salir.
  const alIrse = useRef<() => void>(() => undefined);
  useEffect(() => {
    alIrse.current = () => {
      const decir = (mensaje: string) => afuera.current?.(`Notas de ${nombre}: ${mensaje}`);
      // Con un choque no se guarda lo que no se eligió; si se fue sin pasar por la pregunta, se dice.
      if (enChoque.current !== null) {
        if (normal(textoActual.current) !== normal(enChoque.current)) decir(CAMBIADAS_POR_OTRO);
      } else if (sinSaber.current) decir(`${TITULO_SIN_SABER} ${TEXTO_SIN_SABER}`);
      else encolar();
    };
  });
  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
      alIrse.current();
    };
  }, []);

  const conflicto = estado.tipo === "conflicto" ? estado : null;
  const hayChoque = conflicto !== null;
  const avisarChoque = useRef(alChocar);
  useEffect(() => {
    avisarChoque.current = alChocar;
  });
  useEffect(() => {
    if (!hayChoque) return;
    // Lo que tenía el foco puede estar por esconderse (las acciones del turno): pasa a lo escrito.
    const actual = document.activeElement;
    if (actual === document.body || actual?.closest(".ui-talon-pie")) campo.current?.focus();
    avisarChoque.current?.(true);
    return () => avisarChoque.current?.(false);
  }, [hayChoque]);

  function descartar(guardadas: string) {
    enChoque.current = null;
    fijarBase(guardadas);
    escribir(guardadas);
    setEstado({ tipo: "quieto" });
  }

  /** Con lo que hay guardado a la vista: entró, no entró, o hay otra cosa (y entonces se elige). */
  function verComoQuedo(mandado: string) {
    sinSaber.current = false;
    const guardadas = leidas.current;
    campo.current?.focus();
    if (guardadas === undefined) setEstado({ tipo: "quieto" });
    else if (normal(guardadas) === normal(mandado)) {
      fijarBase(mandado);
      setEstado({ tipo: "guardado" });
    } else if (normal(guardadas) === normal(baseActual.current)) {
      setEstado({ tipo: "fallo", mensaje: NO_SE_GUARDARON });
    } else {
      enChoque.current = guardadas ?? "";
      setEstado({ tipo: "conflicto", guardadas: guardadas ?? "" });
    }
  }

  function resolver(guardadas: string, usarLasGuardadas: boolean) {
    enChoque.current = null;
    fijarBase(guardadas);
    setEstado({ tipo: "quieto" });
    campo.current?.focus();
    if (usarLasGuardadas) escribir(guardadas);
    else encolar();
  }

  if (!puedeEditar) {
    return (
      <section className="notas" aria-label="Notas internas">
        <h3 tabIndex={-1}>Notas internas</h3>
        <p className="notas-texto">{notas || "Sin notas."}</p>
        <p className="notas-ayuda">Solo las ve tu negocio.</p>
      </section>
    );
  }

  return (
    <section ref={seccion} className="notas" aria-label="Notas internas">
      <AvisoDeCambios
        hayCambios={normal(texto) !== normal(conflicto ? conflicto.guardadas : base)}
        propia={
          conflicto
            ? {
                titulo: "¿Salir sin guardar tu nota?",
                confirmar: "Sí, salir",
                volver: "Volver",
                alSalir: () => descartar(conflicto.guardadas),
              }
            : undefined
        }
      />
      {conflicto ? (
        <>
          <h3>Notas internas</h3>
          <p className="notas-choque" role="alert">
            Alguien cambió esta nota mientras la editabas.
          </p>
        </>
      ) : (
        <label htmlFor={id}>Notas internas</label>
      )}
      {conflicto && (
        <div className="notas-otra" role="group" aria-labelledby={`${id}-otra`}>
          <p id={`${id}-otra`} className="notas-rotulo">
            Ahora dice
          </p>
          <p className="notas-texto notas-guardadas">{conflicto.guardadas || "Sin notas."}</p>
        </div>
      )}
      {conflicto && (
        <label className="notas-rotulo" htmlFor={id}>
          Lo tuyo, sin guardar
        </label>
      )}
      <textarea
        ref={campo}
        id={id}
        rows={3}
        maxLength={LARGO_DE_NOTAS}
        aria-describedby={conflicto ? undefined : `${id}-ayuda`}
        value={texto}
        onFocus={alEditar}
        onChange={(e) => {
          escribir(e.target.value);
          if (estado.tipo === "guardado") setEstado({ tipo: "quieto" });
        }}
        onBlur={encolar}
      />
      {!conflicto && (
        <p id={`${id}-ayuda`} className="notas-ayuda">
          Solo las ve tu negocio.
        </p>
      )}
      <p className="notas-ayuda notas-estado" aria-live="polite">
        {estado.tipo === "guardando" ? "Guardando…" : estado.tipo === "guardado" ? "Guardado" : ""}
      </p>
      {estado.tipo === "fallo" && (
        <div className="notas-fallo">
          <p role="alert">{estado.mensaje}</p>
          <Boton
            variante="contorno"
            onClick={() => {
              campo.current?.focus();
              encolar();
            }}
          >
            Reintentar
          </Boton>
        </div>
      )}
      {estado.tipo === "sin_saber" && (
        <NoSabemosSiSeGuardo
          alVer={async () => {
            leidas.current = undefined;
            leidas.current = (await detalleCliente(clienteId)).notas;
          }}
          alVisto={() => verComoQuedo(estado.mandado)}
        />
      )}
      {conflicto && (
        <div className="notas-elegir">
          <Boton onClick={() => resolver(conflicto.guardadas, false)}>Guardar la mía</Boton>
          <Boton variante="contorno" onClick={() => resolver(conflicto.guardadas, true)}>
            Quedarme con la otra
          </Boton>
        </div>
      )}
    </section>
  );
}
