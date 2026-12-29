import type { ComponentProps } from "react";
import { clases } from "./clases";
import { Etiquetado, type PropsDeEtiquetado } from "./Etiquetado";

/** Campo de texto con su etiqueta. */
export function Campo({ etiqueta, ayuda, error, className, ...resto }: PropsDeEtiquetado & Omit<ComponentProps<"input">, "id">) {
  return (
    <Etiquetado etiqueta={etiqueta} ayuda={ayuda} error={error}>
      {(atributos) => <input {...resto} {...atributos} className={clases("ui-control", className)} />}
    </Etiquetado>
  );
}
