import { useSinSaber } from "../../compartido/useSinSaber";
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { quitarLogo, subirLogo, type RespuestaLogo } from "../../api/marca";
import { achicarLogo } from "./achicarLogo";
import { mensajeDeQuitarLogo, mensajeDeSubirLogo } from "./mensajes";
import { ACEPTA_LOGO, errorDeArchivoLogo } from "./validaciones";

interface Props {
  releer: () => Promise<unknown>;
  alRever: () => void;
  hayLogo: boolean;
  /** Lo que se ve en la placa: el archivo elegido o el logo guardado. */
  logoUrl: string | null;
  /** El backend guardó o quitó el logo: trae los settings y la URL pública del logo guardado. */
  alCambiarLogo: (respuesta: RespuestaLogo) => void;
  /** Vista previa del archivo elegido que todavía no se subió; `null` si no hay. */
  alCambiarImagen: (url: string | null) => void;
}

/** Subir y quitar el logo. El archivo se valida (tipo y peso) antes de enviarlo. */
export function SeccionLogo({ hayLogo, logoUrl, alCambiarLogo, alCambiarImagen, releer, alRever }: Props) {
  const duda = useSinSaber();
  const [archivo, setArchivo] = useState<File | null>(null);
  const [errorArchivo, setErrorArchivo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [enCurso, setEnCurso] = useState<"subir" | "quitar" | null>(null);
  const [vuelta, setVuelta] = useState(0);
  // Vista previa (blob) del archivo elegido que todavía no se subió; el logo guardado lo muestra la URL del backend.
  const urlElegida = useRef<string | null>(null);
  const bloqueado = useRef(false);
  const entrada = useRef<HTMLInputElement>(null);
  const cambiar = useRef<HTMLButtonElement>(null);
  // Sube con cada acción terminada: el botón usado se deshabilitó o ya no está, y el foco pasa a "Cambiar logo".
  const [hechas, setHechas] = useState(0);
  const [fallida, setFallida] = useState<string | null>(null);

  useEffect(() => {
    if (hechas > 0) cambiar.current?.focus();
  }, [hechas]);

  useEffect(
    () => () => {
      if (urlElegida.current !== null) URL.revokeObjectURL(urlElegida.current);
    },
    [],
  );

  function descartarElegida() {
    if (urlElegida.current !== null) URL.revokeObjectURL(urlElegida.current);
    urlElegida.current = null;
    alCambiarImagen(null);
  }

  function elegir(e: ChangeEvent<HTMLInputElement>) {
    const elegido = e.target.files?.[0];
    setError(null);
    setAviso(null);
    if (elegido === undefined) return;
    const motivo = errorDeArchivoLogo(elegido);
    if (motivo !== null) {
      setErrorArchivo(motivo);
      setArchivo(null);
      descartarElegida();
      return;
    }
    setErrorArchivo(null);
    setArchivo(elegido);
    if (urlElegida.current !== null) URL.revokeObjectURL(urlElegida.current);
    urlElegida.current = URL.createObjectURL(elegido);
    alCambiarImagen(urlElegida.current);
  }

  async function ejecutar(accion: "subir" | "quitar") {
    if (bloqueado.current) return;
    bloqueado.current = true;
    setEnCurso(accion);
    setError(null);
    setAviso(null);
    // Con la pregunta abierta el foco es suyo.
    let preguntando = false;
    try {
      if (accion === "subir") {
        if (archivo === null) return;
        let aSubir: Blob;
        try {
          aSubir = await achicarLogo(archivo);
        } catch (e) {
          // No salió nada del navegador: no hay nada que ir a mirar.
          setError(mensajeDeSubirLogo(e));
          return;
        }
        alCambiarLogo(await subirLogo(aSubir));
        descartarElegida();
        setArchivo(null);
        setVuelta((v) => v + 1);
        setAviso("Logo guardado.");
      } else {
        alCambiarLogo(await quitarLogo());
        setArchivo(null);
        setVuelta((v) => v + 1);
        descartarElegida();
        setAviso("Logo quitado.");
      }
    } catch (e) {
      preguntando = duda.preguntar(e, releer, alRever);
      if (!preguntando) setError(accion === "subir" ? mensajeDeSubirLogo(e) : mensajeDeQuitarLogo(e));
    } finally {
      bloqueado.current = false;
      setEnCurso(null);
      if (!preguntando) setHechas((h) => h + 1);
    }
  }

  return (
    <div className="ajustes-tarjeta apariencia-logo" role="group" aria-label="Logo">
      <h2>Logo</h2>
      <p id="ayuda-logo">PNG, JPG o WebP de hasta 1 MB. No se aceptan SVG.</p>
      <div className="apariencia-logo-fila">
        <span className="apariencia-placa" aria-hidden="true">
          {logoUrl !== null && logoUrl !== fallida && <img src={logoUrl} alt="" onError={() => setFallida(logoUrl)} />}
        </span>
        <button
          ref={cambiar}
          type="button"
          className="ajustes-secundario"
          disabled={enCurso !== null}
          onClick={() => entrada.current?.click()}
          aria-describedby={errorArchivo ? "error-archivo-logo ayuda-logo" : "ayuda-logo"}
        >
          Cambiar logo
        </button>
        {/* El selector nativo queda fuera de la vista y del orden de tabulación: lo abre el botón. */}
        <input
          key={vuelta}
          ref={entrada}
          className="ui-solo-lectores"
          type="file"
          tabIndex={-1}
          aria-label="Archivo del logo"
          accept={ACEPTA_LOGO}
          disabled={enCurso !== null}
          onChange={elegir}
        />
      </div>
      <div className="campo">
        {errorArchivo && (
          <p id="error-archivo-logo" role="alert">
            {errorArchivo}
          </p>
        )}
      </div>
      {archivo !== null && (
        <>
          <p>El logo elegido todavía no se subió.</p>
          <button type="button" className="ajustes-guardar" disabled={enCurso !== null} onClick={() => void ejecutar("subir")}>
            {enCurso === "subir" ? "Subiendo…" : "Subir logo"}
          </button>
        </>
      )}
      {hayLogo && (
        <button type="button" className="ajustes-enlace" disabled={enCurso !== null} onClick={() => void ejecutar("quitar")}>
          {enCurso === "quitar" ? "Quitando…" : "Quitar logo"}
        </button>
      )}
      {error && <p role="alert">{error}</p>}
      {aviso && <p role="status">{aviso}</p>}
      {duda.hoja}
    </div>
  );
}
