import { useState } from "react";
import { useTurnstile, type ResultadoDeEnvio } from "../../../compartido/acceso/WidgetTurnstile";
import { validarDatos, type CampoDelFormulario, type DatosDelFormulario, type ErroresDelFormulario } from "./datos";
import { FormularioDeDatos } from "./FormularioDeDatos";
import { FALLA_DE_VERIFICACION, FALTA_LA_VERIFICACION } from "./mensajes";

/** Datos sin sesión: el formulario con la verificación anti-robots, que vive solo mientras está en pantalla. */
export function DatosConVerificacion({
  datos,
  onDatos,
  errores,
  mensaje,
  enviando,
  enfocar,
  textoBoton,
  textoEnviando,
  onErrores,
  onEnviar,
  soloEmail = false,
}: {
  datos: DatosDelFormulario;
  onDatos: (d: DatosDelFormulario) => void;
  errores: ErroresDelFormulario;
  mensaje: string | null;
  enviando: boolean;
  enfocar: { campo: CampoDelFormulario } | null;
  textoBoton: string;
  textoEnviando: string;
  onErrores: (errores: ErroresDelFormulario, texto?: string | null) => void;
  onEnviar: (token: string | null) => Promise<ResultadoDeEnvio>;
  /** Solo se pide el email: quien vuelve a ingresar tras vencer su sesión no ve lo que había escrito. */
  soloEmail?: boolean;
}) {
  const turnstile = useTurnstile("pedir_codigo", FALLA_DE_VERIFICACION);
  const [falta, setFalta] = useState(false);
  const enviar = async () => {
    let encontrados = validarDatos(datos, { email: true });
    if (soloEmail) encontrados = encontrados.email === undefined ? {} : { email: encontrados.email };
    if (Object.keys(encontrados).length > 0) {
      setFalta(false);
      onErrores(encontrados);
      return;
    }
    if (turnstile.activo && turnstile.token === null) {
      onErrores({});
      setFalta(true);
      return;
    }
    setFalta(false);
    // El token se gasta al llegar al servidor: solo un intento rechazado pide uno nuevo.
    turnstile.tras(await onEnviar(turnstile.token));
  };
  return (
    <FormularioDeDatos
      datos={datos}
      onDatos={onDatos}
      errores={errores}
      conEmail
      conDatos={!soloEmail}
      conPolitica={!soloEmail}
      mensaje={mensaje}
      enviando={enviando}
      textoBoton={textoBoton}
      textoEnviando={textoEnviando}
      extra={
        turnstile.widget !== null && (
          <div className="verificacion">
            {turnstile.widget}
            {falta && turnstile.token === null && (
              <p role="alert" className="campo-error">
                {FALTA_LA_VERIFICACION}
              </p>
            )}
          </div>
        )
      }
      enfocar={enfocar}
      onEnviar={() => void enviar()}
    />
  );
}
