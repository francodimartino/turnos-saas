import type { ComponentProps } from "react";
import { clases } from "./clases";
import { Etiquetado, type PropsDeEtiquetado } from "./Etiquetado";

/** Lista desplegable nativa con su etiqueta; las opciones van como hijos. */
export function Select({ etiqueta, ayuda, error, className, ...resto }: PropsDeEtiquetado & Omit<ComponentProps<"select">, "id">) {
  return (
    <Etiquetado etiqueta={etiqueta} ayuda={ayuda} error={error}>
      {(atributos) => <select {...resto} {...atributos} className={clases("ui-control", className)} />}
    </Etiquetado>
  );
}
