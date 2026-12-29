import type { ComponentProps } from "react";
import { clases } from "./clases";

interface Props extends ComponentProps<"button"> {
  variante?: "primario" | "secundario" | "peligro";
}

/** Botón en pastilla. `type="button"` salvo que se pida otro: nunca envía un formulario sin querer. */
export function Boton({ variante = "primario", type = "button", className, ...resto }: Props) {
  return <button {...resto} type={type} className={clases("ui-boton", `ui-boton-${variante}`, className)} />;
}
