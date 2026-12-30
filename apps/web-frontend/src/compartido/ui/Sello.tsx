import { clases } from "./clases";

/** El sello que cae sobre el talón. Se pone solo cuando el servidor ya confirmó lo que dice. */
export function Sello({ texto, variante = "hecho" }: { texto: string; variante?: "hecho" | "agendado" }) {
  return (
    <span className={clases("ui-sello", `ui-sello-${variante}`)} aria-live="polite">
      {texto}
    </span>
  );
}
