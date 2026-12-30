import { useState } from "react";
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

function Apariencia({ inicial, logoUrlInicial }: { inicial: SettingsMarca; logoUrlInicial: string | null }) {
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
      />
      <FormularioColoresPlazo
        settings={settings}
        principal={principal}
        alCambiarColor={setPrincipal}
        alGuardar={setSettings}
        logoSinSubir={imagenElegida !== null}
      >
        <VistaPrevia principal={principal} imagenElegida={imagenElegida} logoGuardadoUrl={logoGuardadoUrl} hayLogoGuardado={hayLogo} />
      </FormularioColoresPlazo>
    </>
  );
}

function ConPermiso() {
  const { carga, recargar } = useCarga(leerSettings);
  return (
    <EstadoDeCarga carga={carga} reintentar={recargar}>
      {({ settings, logo_url }) => <Apariencia inicial={settings} logoUrlInicial={logo_url ?? null} />}
    </EstadoDeCarga>
  );
}

/** Apariencia del negocio: logo, color y plazo de cancelación (requiere `manage_schedule`). */
export function PaginaApariencia() {
  const puedeEditar = usePermiso("manage_schedule");
  return (
    <section className="ajustes">
      <VolverAHoy />
      <h1>Apariencia</h1>
      {puedeEditar ? <ConPermiso /> : <p>No tenés permiso para cambiar la apariencia del negocio.</p>}
    </section>
  );
}
