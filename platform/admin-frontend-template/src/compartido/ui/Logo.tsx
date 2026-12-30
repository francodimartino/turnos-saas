import { clases } from "./clases";

/** El asterisco, forzado a su forma de texto (sin eso, algunos teléfonos lo dibujan como emoji de otro color). */
const ASTERISCO = "\u2733\uFE0E";

/** Logo de Agendemos. Los lectores de pantalla leen "Agendemos", sin el asterisco. */
export function Logo({ className }: { className?: string }) {
  return (
    <span className={clases("ui-logo", className)}>
      <span aria-hidden="true">
        agendemos<span className="ui-logo-asterisco">{ASTERISCO}</span>
      </span>
      <span className="ui-solo-lectores">Agendemos</span>
    </span>
  );
}
