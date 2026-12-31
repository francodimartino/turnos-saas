import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import { ErrorApi } from "../api/cliente";
import { CLAVE_PERIODO_GRACIA, MINIMO_PERIODO_GRACIA, guardarSetting, listarSettings } from "../api/panel";
import { esAccionCancelada, useReautenticar } from "../auth/Reautenticacion";
import { Hoja } from "../compartido/Hoja";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";
import { Tarjeta } from "../compartido/ui/Tarjeta";
import { EstadoCargando, EstadoError, EstadoVacio } from "../compartido/ui/Estados";
import { mensajeDeError, useCarga } from "../compartido/useCarga";
import { DESDE_CONTRASENA } from "./cuenta/CambiarContrasena";

/** Claves editables (las mismas que valida el backend); el resto se muestra pero no se edita. */
const EDITABLES: Record<string, string> = {
  [CLAVE_PERIODO_GRACIA]: "Período de gracia de la baja de un negocio (días)",
};

export function Settings() {
  const cargar = useCallback(() => listarSettings(), []);
  const { carga, recargar } = useCarga(cargar);
  return (
    <section className="pantalla">
      <h1>Configuración</h1>
      {carga.tipo === "cargando" ? (
        <EstadoCargando />
      ) : carga.tipo === "error" ? (
        <EstadoError mensaje="No pudimos cargar la configuración." alReintentar={recargar} />
      ) : Object.keys(carga.datos).length === 0 ? (
        <EstadoVacio titulo="No hay valores configurados." />
      ) : (
        Object.entries(carga.datos).map(([clave, valor]) =>
          clave in EDITABLES ? (
            <EditorEntero key={clave} clave={clave} etiqueta={EDITABLES[clave] ?? clave} inicial={valor} />
          ) : (
            <p key={clave} className="ui-tarjeta">
              <code>{clave}</code>: <code>{JSON.stringify(valor)}</code> (solo lectura)
            </p>
          ),
        )
      )}
      <TuCuenta />
    </section>
  );
}

/** La propia cuenta de quien administra: no depende de que los valores de la plataforma carguen. */
function TuCuenta() {
  const estado: unknown = useLocation().state;
  const vuelve = (estado as { desde?: unknown } | null)?.desde === DESDE_CONTRASENA.desde;
  const fila = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    if (vuelve) fila.current?.focus();
  }, [vuelve]);
  return (
    <Tarjeta titulo="Tu cuenta">
      <Link ref={fila} to="/configuracion/contrasena" className="ui-enlace-suelto fila-de-cuenta">
        <span>
          <strong>Cambiar contraseña</strong>
          <small>Cierra tus otras sesiones</small>
        </span>
        <span aria-hidden="true">›</span>
      </Link>
    </Tarjeta>
  );
}

function EditorEntero({ clave, etiqueta, inicial }: { clave: string; etiqueta: string; inicial: unknown }) {
  const [texto, setTexto] = useState(String(inicial ?? ""));
  const [vigente, setVigente] = useState<unknown>(inicial);
  const [error, setError] = useState<string | null>(null);
  const [errorDeCampo, setErrorDeCampo] = useState<string | null>(null);
  const campo = useRef<HTMLInputElement>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  // Valor nuevo pendiente de confirmar: el backend avisó que es una reducción del período vigente.
  const [pendiente, setPendiente] = useState<number | null>(null);
  const esGracia = clave === CLAVE_PERIODO_GRACIA;
  const reautenticar = useReautenticar();

  async function enviar(valor: number, confirmar: boolean) {
    setOcupado(true);
    try {
      const r = await reautenticar(() => guardarSetting(clave, valor, esGracia ? confirmar : undefined));
      setTexto(String(r.hasta));
      setVigente(r.hasta);
      setPendiente(null);
      setAviso(`Guardado: ${String(r.desde ?? "sin valor")} → ${String(r.hasta)}.`);
    } catch (err) {
      if (esAccionCancelada(err)) {
        setPendiente(null);
        setError("Cancelaste la verificación: la configuración no se guardó.");
      } else if (err instanceof ErrorApi && err.estado === 409 && err.codigo === "confirmacion_reduccion_requerida") {
        setPendiente(valor);
      } else if (err instanceof ErrorApi && esGracia && (err.codigo === "parametros_invalidos" || err.codigo === "datos_invalidos")) {
        setPendiente(null);
        setErrorDeCampo(`El período de gracia mínimo es de ${MINIMO_PERIODO_GRACIA} días.`);
      } else {
        setPendiente(null);
        setError(mensajeDeError(err));
      }
    } finally {
      setOcupado(false);
    }
  }

  // Corre después de que una hoja que se cierra devuelve el foco: queda en el campo con el error.
  useEffect(() => {
    if (errorDeCampo !== null && !ocupado) campo.current?.focus();
  }, [errorDeCampo, ocupado]);

  async function guardar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setErrorDeCampo(null);
    setAviso(null);
    setPendiente(null);
    if (!/^[1-9]\d*$/.test(texto.trim())) {
      setErrorDeCampo("Ingresá un número entero de días mayor que cero.");
      return;
    }
    const valor = Number(texto.trim());
    if (esGracia && valor < MINIMO_PERIODO_GRACIA) {
      setErrorDeCampo(`El período de gracia mínimo es de ${MINIMO_PERIODO_GRACIA} días.`);
      return;
    }
    // Reducción respecto del vigente: se confirma ANTES de cualquier PUT.
    if (esGracia && typeof vigente === "number" && valor < vigente) {
      await abrirConfirmacion(valor);
      return;
    }
    await enviar(valor, false);
  }

  /** Relee el valor vigente del backend para que el "de X a Y" no quede desactualizado y reevalúa la reducción. */
  async function abrirConfirmacion(valor: number) {
    setOcupado(true);
    let actual: unknown = vigente;
    try {
      actual = (await listarSettings())[clave];
      setVigente(actual);
    } catch {
      // Sin lectura se usa el último valor conocido; el backend sigue siendo el árbitro final.
    } finally {
      setOcupado(false);
    }
    if (typeof actual === "number" && valor < actual) setPendiente(valor);
    else await enviar(valor, false);
  }

  return (
    <form onSubmit={(e) => void guardar(e)} noValidate>
      <div className="ui-tarjeta">
        <Campo
          ref={campo}
          etiqueta={etiqueta}
          inputMode="numeric"
          value={texto}
          error={errorDeCampo ?? undefined}
          onChange={(e) => {
            setTexto(e.target.value);
            setErrorDeCampo(null);
          }}
        />
      </div>
      <Boton type="submit" className="boton-ancho" disabled={ocupado}>
        {ocupado ? "Guardando…" : "Guardar"}
      </Boton>
      {pendiente !== null && (
        <Hoja titulo="¿Reducir el período de gracia?" ocupada={ocupado} alCerrar={() => setPendiente(null)}>
          <p>
            Vas a pasar el período de gracia de {String(vigente ?? "?")} a {pendiente} días. Bajar el período de gracia hace que
            la purga diaria borre antes los negocios dados de baja; es irreversible.
          </p>
          <div className="hoja-botones">
            <Boton variante="peligro" disabled={ocupado} onClick={() => void enviar(pendiente, true)}>
              {ocupado ? "Confirmando…" : "Confirmar reducción"}
            </Boton>
            <Boton variante="secundario" disabled={ocupado} onClick={() => setPendiente(null)}>
              Volver
            </Boton>
          </div>
        </Hoja>
      )}
      {aviso && <p role="status">{aviso}</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
