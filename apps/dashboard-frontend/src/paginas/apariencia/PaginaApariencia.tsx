import { useRef, useState } from "react";
import { leerSettings } from "../../api/catalogo";
import type { RespuestaLogo, SettingsMarca } from "../../api/marca";
import { EstadoDeCarga } from "../../compartido/EstadoDeCarga";
import { useCarga } from "../../compartido/useCarga";
import { VolverAHoy } from "../../compartido/VolverAHoy";
import { usePermiso } from "../../compartido/usePermiso";
import { FormularioColoresPlazo } from "./FormularioColoresPlazo";
import { SeccionLogo } from "./SeccionLogo";
import { VistaPrevia } from "./VistaPrevia";
import "../../compartido/ajustes.css";
import "./apariencia.css";

interface PropsApariencia {
  inicial: SettingsMarca;
  logoUrlInicial: string | null;
  /** Volver a leer lo guardado y arrancar de nuevo desde ahí. */
  releer: () => Promise<unknown>;
  alRever: () => void;
}

function Apariencia({ inicial, logoUrlInicial, releer, alRever }: PropsApariencia) {
  const [settings, setSettings] = useState(inicial);
  // URL pública del logo guardado: la traen leer, subir y quitar el logo; guardar colores o plazo no la cambia.
  const [logoGuardadoUrl, setLogoGuardadoUrl] = useState(logoUrlInicial);
  const [principal, setPrincipal] = useState(inicial.color_principal ?? "");
  // Archivo elegido que todavía no se subió (vista previa local).
  const [imagenElegida, setImagenElegida] = useState<string | null>(null);
  const hayLogo = (settings.logo_ruta ?? null) !== null;

  return (
    <>
      <SeccionLogo
        hayLogo={hayLogo}
        logoUrl={imagenElegida ?? logoGuardadoUrl}
        alCambiarLogo={(respuesta: RespuestaLogo) => {
          setSettings(respuesta.settings);
          setLogoGuardadoUrl(respuesta.logo_url ?? null);
        }}
        alCambiarImagen={setImagenElegida}
        releer={releer}
        alRever={alRever}
      />
      <FormularioColoresPlazo
        settings={settings}
        principal={principal}
        alCambiarColor={setPrincipal}
        alGuardar={setSettings}
        logoSinSubir={imagenElegida !== null}
        releer={releer}
        alRever={alRever}
      >
        <VistaPrevia principal={principal} imagenElegida={imagenElegida} logoGuardadoUrl={logoGuardadoUrl} hayLogoGuardado={hayLogo} />
      </FormularioColoresPlazo>
    </>
  );
}

function ConPermiso() {
  const { carga, recargar } = useCarga(leerSettings);
  const leido = useRef<Awaited<ReturnType<typeof leerSettings>>>(undefined);
  const [releido, setReleido] = useState<{ datos?: Awaited<ReturnType<typeof leerSettings>>; vuelta: number }>({ vuelta: 0 });
  const releer = async () => {
    leido.current = await leerSettings();
  };
  const alRever = () => setReleido((r) => ({ datos: leido.current, vuelta: r.vuelta + 1 }));
  return (
    <EstadoDeCarga carga={carga} reintentar={recargar}>
      {(datos) => {
        const { settings, logo_url } = releido.datos ?? datos;
        return (
          <Apariencia key={releido.vuelta} inicial={settings} logoUrlInicial={logo_url ?? null} releer={releer} alRever={alRever} />
        );
      }}
    </EstadoDeCarga>
  );
}

/** Apariencia del negocio: logo, color y plazo de cancelación (requiere `manage_schedule`). */
export function PaginaApariencia() {
  const puedeEditar = usePermiso("manage_schedule");
  return (
    <section className="ajustes">
      <VolverAHoy />
      <h1 tabIndex={-1} data-foco-de-respaldo>
        Apariencia
      </h1>
      {puedeEditar ? <ConPermiso /> : <p>No tenés permiso para cambiar la apariencia del negocio.</p>}
    </section>
  );
}
