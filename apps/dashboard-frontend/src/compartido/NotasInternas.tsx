import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ErrorApi } from "../api/cliente";
import { detalleCliente, modificarCliente } from "../api/clientes";
import { contarCambiosDeNegocio } from "../api/negocioActivo";
import { personaActiva } from "../api/personaActiva";
import { AvisoDeCambios } from "./AvisoDeCambios";
import { AVISO_DATOS_SENSIBLES } from "./datosSensibles";
import { erroresDeApi } from "./errores";
import { Boton } from "./ui/Boton";
import "./notas.css";

/** El tope de la base. */
export const LARGO_DE_NOTAS = 1000;

const normal = (notas: string | null) => (notas ?? "").trim();

type Estado =
  | { tipo: "quieto" | "guardando" | "guardado" }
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
}

/**
 * Las notas internas de una ficha. Se guardan al salir del campo y nunca pisan lo que escribió otra persona: antes de
 * guardar se vuelve a leer la ficha y, si cambió desde que se abrió, se pregunta.
 */
export function NotasInternas({ clienteId, nombre, notas, puedeEditar, alFallarAfuera, alEditar }: Props) {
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
        avisar("no se guardaron, porque alguien más las cambió.", { tipo: "conflicto", guardadas: guardadas ?? "" });
        return;
      }
      if (cambioQuien()) return;
      mandado = true;
      await modificarCliente(clienteId, { notas: normal(mio) === "" ? null : mio });
      fijarBase(mio);
      if (montado.current) setEstado({ tipo: "guardado" });
    } catch (e) {
      const incierto = !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500;
      const mensaje = !incierto
        ? (erroresDeApi(e).general ?? "No se pudo completar la operación")
        : mandado
          ? "No pudimos confirmar si se guardaron."
          : "No se guardaron. Probá de nuevo.";
      avisar(mensaje, { tipo: "fallo", mensaje });
    }
  }, [clienteId, nombre, cambioQuien]);

  const encolar = useCallback(() => {
    cola.current = cola.current.then(guardar);
  }, [guardar]);

  // Cerrar la hoja con Escape no dispara `blur`: lo escrito se guarda al salir.
  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
      encolar();
    };
  }, [encolar]);

  function resolver(guardadas: string, usarLasGuardadas: boolean) {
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
    <section className="notas" aria-label="Notas internas">
      <AvisoDeCambios hayCambios={normal(texto) !== normal(base)} />
      <label htmlFor={id}>Notas internas</label>
      <textarea
        ref={campo}
        id={id}
        rows={3}
        maxLength={LARGO_DE_NOTAS}
        aria-describedby={`${id}-ayuda`}
        value={texto}
        onFocus={alEditar}
        onChange={(e) => {
          escribir(e.target.value);
          if (estado.tipo === "guardado") setEstado({ tipo: "quieto" });
        }}
        onBlur={() => {
          if (estado.tipo !== "conflicto") encolar();
        }}
      />
      <p id={`${id}-ayuda`} className="notas-ayuda">
        Solo las ve tu negocio. {AVISO_DATOS_SENSIBLES}
      </p>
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
      {estado.tipo === "conflicto" && (
        <div className="notas-fallo">
          <p role="alert">Alguien más cambió estas notas mientras escribías. No pisamos nada.</p>
          <p className="notas-texto">Lo guardado: {estado.guardadas || "sin notas."}</p>
          <Boton variante="contorno" onClick={() => resolver(estado.guardadas, true)}>
            Usar lo guardado
          </Boton>
          <Boton variante="contorno" onClick={() => resolver(estado.guardadas, false)}>
            Guardar lo mío
          </Boton>
        </div>
      )}
    </section>
  );
}
