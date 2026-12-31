import { useEffect, useRef, type ReactNode } from "react";
import { pedirSalida } from "./salidas";
import { useTituloAjustado } from "./ui/useTituloAjustado";

interface Props {
  /** La sección a la que se vuelve. */
  seccion: string;
  titulo: string;
  alVolver: () => void;
  children: ReactNode;
}

/**
 * El modelo formulario de las secciones de "Más": "‹ {sección}", título y lo que se edita. Al abrirse, el foco va al
 * título; si hay cambios sin guardar (`AvisoDeCambios`), volver pregunta antes.
 */
export function FormularioDeSeccion({ seccion, titulo, alVolver, children }: Props) {
  const encabezado = useRef<HTMLHeadingElement>(null);
  useEffect(() => encabezado.current?.focus(), []);
  useTituloAjustado(encabezado);
  return (
    <section className="ajustes">
      <button type="button" className="ui-enlace-suelto ajustes-volver lista-volver" aria-label={`Volver a ${seccion}`} onClick={() => pedirSalida(alVolver)}>
        ‹ {seccion}
      </button>
      <h1 ref={encabezado} tabIndex={-1}>
        {titulo}
      </h1>
      {children}
    </section>
  );
}
