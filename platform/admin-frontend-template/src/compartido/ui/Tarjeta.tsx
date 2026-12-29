import { useId, type ComponentProps } from "react";
import { clases } from "./clases";

interface Props extends ComponentProps<"section"> {
  /** Si está, la tarjeta es una región con ese nombre. */
  titulo?: string;
}

export function Tarjeta({ titulo, className, children, ...resto }: Props) {
  const id = useId();
  return (
    <section {...resto} className={clases("ui-tarjeta", className)} aria-labelledby={titulo ? id : undefined}>
      {titulo && (
        <h2 id={id} className="ui-tarjeta-titulo">
          {titulo}
        </h2>
      )}
      {children}
    </section>
  );
}
