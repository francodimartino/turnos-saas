import { useCallback, useState, type FormEvent } from "react";
import { ErrorApi } from "../api/cliente";
import { CLAVE_PERIODO_GRACIA, MINIMO_PERIODO_GRACIA, guardarSetting, listarSettings } from "../api/panel";
import { esAccionCancelada, useReautenticar } from "../auth/Reautenticacion";
import { ConCarga } from "../compartido/ConCarga";
import { mensajeDeError, useCarga } from "../compartido/useCarga";
import { Boton } from "../compartido/ui/Boton";
import { Campo } from "../compartido/ui/Campo";

/** Claves editables (las mismas que valida el backend); el resto se muestra pero no se edita. */
const EDITABLES: Record<string, string> = {
  [CLAVE_PERIODO_GRACIA]: "Período de gracia de la baja de un negocio (días)",
};

export function Settings() {
  const cargar = useCallback(() => listarSettings(), []);
  const { carga } = useCarga(cargar);
  return (
    <section>
      <h1>Configuración de la plataforma</h1>
      <ConCarga
        carga={carga}
        hijos={(settings) => (
          <div className="ui-tarjeta panel">
            {Object.keys(settings).length === 0 && <p>No hay valores configurados.</p>}
            {Object.entries(settings).map(([clave, valor]) =>
              clave in EDITABLES ? (
                <EditorEntero key={clave} clave={clave} etiqueta={EDITABLES[clave] ?? clave} inicial={valor} />
              ) : (
                <p key={clave}>
                  <code>{clave}</code>: <code>{JSON.stringify(valor)}</code> (solo lectura)
                </p>
              ),
            )}
          </div>
        )}
      />
    </section>
  );
}

function EditorEntero({ clave, etiqueta, inicial }: { clave: string; etiqueta: string; inicial: unknown }) {
  const [texto, setTexto] = useState(String(inicial ?? ""));
  const [vigente, setVigente] = useState<unknown>(inicial);
  const [error, setError] = useState<string | null>(null);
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
        setError(`El período de gracia mínimo es de ${MINIMO_PERIODO_GRACIA} días.`);
      } else {
        setPendiente(null);
        setError(mensajeDeError(err));
      }
    } finally {
      setOcupado(false);
    }
  }

  async function guardar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setAviso(null);
    setPendiente(null);
    if (!/^[1-9]\d*$/.test(texto.trim())) {
      setError("Ingresá un número entero de días mayor que cero.");
      return;
    }
    const valor = Number(texto.trim());
    if (esGracia && valor < MINIMO_PERIODO_GRACIA) {
      setError(`El período de gracia mínimo es de ${MINIMO_PERIODO_GRACIA} días.`);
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
    <form className="formulario" onSubmit={(e) => void guardar(e)}>
      <Campo etiqueta={etiqueta} inputMode="numeric" value={texto} onChange={(e) => setTexto(e.target.value)} />
      <Boton type="submit" disabled={ocupado}>
        Guardar
      </Boton>
      {pendiente !== null && (
        <div role="alertdialog" aria-labelledby={`titulo-reduccion-${clave}`} className="confirmacion">
          <h3 id={`titulo-reduccion-${clave}`}>Confirmar la reducción del período de gracia</h3>
          <p>
            Vas a pasar el período de gracia de {String(vigente ?? "?")} a {pendiente} días. Bajar el período de gracia
            hace que la purga diaria borre antes los negocios dados de baja; es irreversible.
          </p>
          <div className="acciones">
            <Boton variante="peligro" disabled={ocupado} onClick={() => void enviar(pendiente, true)}>
              Confirmar reducción
            </Boton>
            <Boton variante="secundario" disabled={ocupado} onClick={() => setPendiente(null)}>
              Cancelar
            </Boton>
          </div>
        </div>
      )}
      {aviso && <p role="status">{aviso}</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
