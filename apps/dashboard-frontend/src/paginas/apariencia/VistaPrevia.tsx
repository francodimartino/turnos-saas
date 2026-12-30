import { useState } from "react";
import { temaDeReserva } from "./temaDeReserva";

interface Props {
  principal: string;
  /** Vista previa local del archivo elegido que todavía no se subió; tiene prioridad sobre el logo guardado. */
  imagenElegida: string | null;
  /** URL pública del logo guardado; `null` si no hay logo o el backend no pudo armar una. */
  logoGuardadoUrl: string | null;
  /** Hay un logo guardado en el negocio aunque no se pueda mostrar acá (sin URL o con una imagen que no carga). */
  hayLogoGuardado: boolean;
}

/** Cómo se ve la página de reservas con el color y el logo actuales (todavía sin guardar). */
export function VistaPrevia({ principal, imagenElegida, logoGuardadoUrl, hayLogoGuardado }: Props) {
  const tema = temaDeReserva(principal.trim());
  // Última imagen que falló al cargar: si cambia la imagen a mostrar, se vuelve a intentar con la nueva.
  const [fallida, setFallida] = useState<string | null>(null);
  const logoUrl = imagenElegida ?? logoGuardadoUrl;
  const sePuedeMostrar = logoUrl !== null && logoUrl !== fallida;
  return (
    <div className="ajustes-pila apariencia-previa" role="group" aria-label="Vista previa de la marca">
      <h2>Así se ve</h2>
      <div
        className={tema.contorno ? "apariencia-cabecera apariencia-contorno" : "apariencia-cabecera"}
        data-testid="previa-cabecera"
        style={{ backgroundColor: tema.fondo, color: tema.texto }}
      >
        <div className="apariencia-negocio">
          {sePuedeMostrar && (
            <span className="apariencia-placa">
              <img src={logoUrl} alt="Logo del negocio" onError={() => setFallida(logoUrl)} />
            </span>
          )}
          <strong>Tu negocio</strong>
        </div>
        <span className="apariencia-frase">
          Quiero un{" "}
          <span className="apariencia-palabra" style={{ color: tema.acento, borderColor: tema.subrayado }}>
            corte
          </span>
        </span>
        <span className="apariencia-boton" data-testid="previa-boton" style={{ backgroundColor: tema.boton, color: tema.botonTexto }}>
          Dale, reservar
        </span>
      </div>
      {tema.ajustado && <p>Oscurecimos un poco tu color para que se lea bien.</p>}
      {!sePuedeMostrar &&
        (logoUrl !== null && logoUrl === imagenElegida ? (
          <p>No se pudo mostrar la imagen elegida.</p>
        ) : (
          <p>{hayLogoGuardado ? "Hay un logo guardado; se ve en las páginas de reserva." : "Todavía no hay un logo."}</p>
        ))}
    </div>
  );
}
