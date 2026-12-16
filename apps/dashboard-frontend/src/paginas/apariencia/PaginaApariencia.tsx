import { useState } from "react";
import { leerSettings } from "../../api/catalogo";
import type { RespuestaLogo, SettingsMarca } from "../../api/marca";
import { Estado } from "../../compartido/Estado";
import { useCarga } from "../../compartido/useCarga";
import { usePermiso } from "../../compartido/usePermiso";
import { FormularioColoresPlazo } from "./FormularioColoresPlazo";
import { SeccionLogo } from "./SeccionLogo";
import { VistaPrevia } from "./VistaPrevia";

function Apariencia({ inicial, logoUrlInicial }: { inicial: SettingsMarca; logoUrlInicial: string | null }) {
  const [settings, setSettings] = useState(inicial);
  // URL pública del logo guardado: la traen leer, subir y quitar el logo; guardar colores o plazo no la cambia.
  const [logoGuardadoUrl, setLogoGuardadoUrl] = useState(logoUrlInicial);
  const [principal, setPrincipal] = useState(inicial.color_principal ?? "");
  const [secundario, setSecundario] = useState(inicial.color_secundario ?? "");
  // Archivo elegido que todavía no se subió (vista previa local).
  const [imagenElegida, setImagenElegida] = useState<string | null>(null);
  const hayLogo = (settings.logo_ruta ?? null) !== null;

  return (
    <>
      <VistaPrevia
        principal={principal}
        secundario={secundario}
        imagenElegida={imagenElegida}
        logoGuardadoUrl={logoGuardadoUrl}
        hayLogoGuardado={hayLogo}
      />
      <SeccionLogo
        hayLogo={hayLogo}
        alCambiarLogo={(respuesta: RespuestaLogo) => {
          setSettings(respuesta.settings);
          setLogoGuardadoUrl(respuesta.logo_url ?? null);
        }}
        alCambiarImagen={setImagenElegida}
      />
      <FormularioColoresPlazo
        settings={settings}
        principal={principal}
        secundario={secundario}
        alCambiarColores={(p, s) => {
          setPrincipal(p);
          setSecundario(s);
        }}
        alGuardar={setSettings}
      />
    </>
  );
}

function ConPermiso() {
  const { carga, recargar } = useCarga(leerSettings);
  return (
    <Estado carga={carga} reintentar={recargar}>
      {({ settings, logo_url }) => <Apariencia inicial={settings} logoUrlInicial={logo_url ?? null} />}
    </Estado>
  );
}

/** Apariencia del negocio: logo, colores y plazo de cancelación (requiere `manage_schedule`). */
export function PaginaApariencia() {
  const puedeEditar = usePermiso("manage_schedule");
  return (
    <section>
      <h1>Apariencia</h1>
      {puedeEditar ? <ConPermiso /> : <p>No tenés permiso para cambiar la apariencia del negocio.</p>}
    </section>
  );
}
