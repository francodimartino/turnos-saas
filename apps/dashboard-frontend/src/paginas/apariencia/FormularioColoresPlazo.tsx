import { useSinSaber } from "../../compartido/useSinSaber";
import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { guardarApariencia, type CambiosApariencia, type SettingsMarca } from "../../api/marca";
import { AvisoDeCambios } from "../../compartido/AvisoDeCambios";
import { Campo } from "../../compartido/Campo";
import { MARCA_POR_DEFECTO } from "../../compartido/ui/tema";
import { useFocoEnError } from "../../compartido/useFocoEnError";
import { mensajeDeGuardarApariencia } from "./mensajes";
import { errorDeColor, errorDePlazo, esColorValido, PLAZO_MAXIMO_HORAS, PLAZO_MINIMO_HORAS, PLAZO_POR_DEFECTO_HORAS } from "./validaciones";

interface Props {
  releer: () => Promise<unknown>;
  alRever: () => void;
  settings: SettingsMarca;
  principal: string;
  alCambiarColor: (principal: string) => void;
  alGuardar: (settings: SettingsMarca) => void;
  /** Hay un logo elegido sin subir: también es un cambio que se puede perder. */
  logoSinSubir: boolean;
  /** La vista previa, que va entre los campos y el botón. */
  children: ReactNode;
}

const textoDe = (v: string | null | undefined) => v ?? "";
const plazoDe = (s: SettingsMarca) => (s.cancelacion_plazo_horas == null ? "" : String(s.cancelacion_plazo_horas));

/** Selector nativo de color; solo acepta `#RRGGBB`, así que si el texto no es válido muestra el violeta de la marca. */
function Selector({ etiqueta, valor, alCambiar }: { etiqueta: string; valor: string; alCambiar: (v: string) => void }) {
  return (
    <input
      type="color"
      aria-label={etiqueta}
      value={esColorValido(valor.trim()) ? valor.trim().toLowerCase() : MARCA_POR_DEFECTO.toLowerCase()}
      onChange={(e) => alCambiar(e.target.value)}
    />
  );
}

/**
 * Color del negocio y plazo de cancelación: se guardan juntos y solo se envía lo que cambió. El color secundario ya no
 * se muestra ni se envía: el que tenga guardado el negocio queda como está.
 */
export function FormularioColoresPlazo({ settings, principal, alCambiarColor, alGuardar, logoSinSubir, children, releer, alRever }: Props) {
  const duda = useSinSaber();
  const [plazo, setPlazo] = useState(plazoDe(settings));
  const [errores, setErrores] = useState<Record<string, string>>({});
  const [errorGeneral, setErrorGeneral] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const bloqueado = useRef(false);
  const [formulario, enfocarError] = useFocoEnError<HTMLFormElement>();
  const hayCambios = logoSinSubir || principal.trim() !== textoDe(settings.color_principal) || plazo.trim() !== plazoDe(settings);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (bloqueado.current) return;
    setAviso(null);
    setErrorGeneral(null);
    const erroresNuevos: Record<string, string> = {};
    const errorPrincipal = errorDeColor(principal);
    const errorPlazo = errorDePlazo(plazo);
    if (errorPrincipal) erroresNuevos["color_principal"] = errorPrincipal;
    if (errorPlazo) erroresNuevos["plazo"] = errorPlazo;
    setErrores(erroresNuevos);
    if (Object.keys(erroresNuevos).length > 0) {
      enfocarError();
      return;
    }

    const cambios: CambiosApariencia = {};
    if (principal.trim() !== textoDe(settings.color_principal)) cambios.color_principal = principal.trim() === "" ? null : principal.trim();
    if (plazo.trim() !== plazoDe(settings)) cambios.cancelacion_plazo_horas = plazo.trim() === "" ? null : Number(plazo.trim());
    if (Object.keys(cambios).length === 0) {
      setErrorGeneral("No hay cambios para guardar.");
      return;
    }

    bloqueado.current = true;
    setEnviando(true);
    try {
      const { settings: settingsGuardados } = await guardarApariencia(cambios);
      alGuardar(settingsGuardados);
      setPlazo(plazoDe(settingsGuardados));
      alCambiarColor(textoDe(settingsGuardados.color_principal));
      setAviso("Guardado");
      enfocarError();
    } catch (err) {
      if (!duda.preguntar(err, releer, alRever)) {
        setErrorGeneral(mensajeDeGuardarApariencia(err));
        enfocarError();
      }
    } finally {
      bloqueado.current = false;
      setEnviando(false);
    }
  }

  return (
    <form
      ref={formulario}
      aria-label="Color y plazo de cancelación"
      onSubmit={(e) => void enviar(e)}
      onChange={() => setAviso(null)}
      noValidate
    >
      <AvisoDeCambios hayCambios={hayCambios} />
      <fieldset className="ajustes-tarjeta" disabled={enviando}>
        <h2>Color</h2>
        <Campo etiqueta="Color del negocio" ayuda="Formato #RRGGBB. Vacío: sin color propio." error={errores["color_principal"]}>
          {(a) => (
            <div className="apariencia-color">
              <input {...a} value={principal} maxLength={7} onChange={(e) => alCambiarColor(e.target.value)} />
              <Selector etiqueta="Elegir color del negocio" valor={principal} alCambiar={alCambiarColor} />
            </div>
          )}
        </Campo>
      </fieldset>
      <fieldset className="ajustes-tarjeta" disabled={enviando}>
        <h2>Cancelación</h2>
        <Campo
          etiqueta="Plazo de cancelación (horas)"
          ayuda={`Horas de anticipación con las que el cliente puede cancelar. Entre ${PLAZO_MINIMO_HORAS} y ${PLAZO_MAXIMO_HORAS}. Vacío: ${PLAZO_POR_DEFECTO_HORAS} horas.`}
          error={errores["plazo"]}
        >
          {(a) => (
            <input
              {...a}
              inputMode="numeric"
              placeholder={String(PLAZO_POR_DEFECTO_HORAS)}
              value={plazo}
              onChange={(e) => setPlazo(e.target.value)}
            />
          )}
        </Campo>
      </fieldset>
      {children}
      {errorGeneral && <p data-resultado tabIndex={-1} role="alert">{errorGeneral}</p>}
      {aviso && <p data-resultado tabIndex={-1} role="status">{aviso}</p>}
      <button type="submit" className="ajustes-guardar" disabled={enviando}>
        {enviando ? "Guardando…" : "Guardar"}
      </button>
      {duda.hoja}
    </form>
  );
}
