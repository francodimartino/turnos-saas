import { clases } from "./clases";

interface Props {
  texto: string;
  /** `hecho`: el chico (tareas y panel). `agendado`: el grande del turno del cliente. */
  variante?: "hecho" | "agendado";
  className?: string | undefined;
  /** `false` cuando quien lo contiene ya es la región que lo anuncia. */
  anuncia?: boolean;
}

/** El sello que cae sobre el talón. Se pone solo cuando el servidor ya confirmó lo que dice. */
export function Sello({ texto, variante = "hecho", className, anuncia = true }: Props) {
  return (
    <span className={clases("ui-sello", `ui-sello-${variante}`, className)} aria-live={anuncia ? "polite" : undefined}>
      {texto}
    </span>
  );
}
