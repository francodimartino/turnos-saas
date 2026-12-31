import { useId, useRef, type ReactNode } from "react";
import { Logo } from "./ui/Logo";
import { useTituloAjustado } from "./ui/useTituloAjustado";
import "./entrada.css";

interface Props {
  titulo: string;
  /**
   * Para qué sirve la pantalla, cuando el título visible es un saludo que no lo dice: queda como segundo encabezado
   * (solo para lectores) y le da nombre al contenido.
   */
  proposito?: string;
  children: ReactNode;
}

/** Marco de las pantallas para entrar al panel: logo arriba, tarjeta angosta y sin menú. */
export function Entrada({ titulo, proposito, children }: Props) {
  const id = useId();
  const encabezado = useRef<HTMLHeadingElement>(null);
  useTituloAjustado(encabezado);
  return (
    <main className="entrada">
      <Logo />
      <div className="entrada-tarjeta">
        <h1 ref={encabezado}>{titulo}</h1>
        {proposito === undefined ? (
          children
        ) : (
          <section aria-labelledby={id}>
            <h2 id={id} className="ui-solo-lectores">
              {proposito}
            </h2>
            {children}
          </section>
        )}
      </div>
    </main>
  );
}

/** Mientras se resuelve la sesión: bloques con la forma de la tarjeta, que recién se ven si tarda (300 ms, en CSS). */
export function CargandoEntrada() {
  return (
    <main className="entrada">
      <Logo />
      <p role="status" className="ui-solo-lectores">
        Cargando…
      </p>
      <div className="entrada-tarjeta entrada-esqueleto" aria-busy="true">
        <span aria-hidden="true" />
        <span aria-hidden="true" />
        <span aria-hidden="true" />
      </div>
    </main>
  );
}
