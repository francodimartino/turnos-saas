import type { ReactNode, Ref } from "react";

/** Los estados comunes de las pantallas de un enlace privado. */

export function CargandoEnlace({ texto }: { texto: string }) {
  return (
    <div role="status" aria-busy="true" className="enlace-cargando">
      <span className="solo-lectores">{texto}</span>
      <div className="enlace-forma" aria-hidden="true">
        <div className="esqueleto enlace-esqueleto" />
        <div className="esqueleto enlace-esqueleto-titulo" />
        <div className="esqueleto enlace-esqueleto-boton" />
      </div>
    </div>
  );
}

export function NoSePudoCargar({ mensaje, onReintentar }: { mensaje: string; onReintentar: () => void }) {
  return (
    <section className="reserva-paso">
      <h2 className="reserva-titulo">Algo se trabó.</h2>
      <p role="alert" className="mensaje-error">
        {mensaje}
      </p>
      <button type="button" className="reserva-principal" onClick={onReintentar}>
        Reintentar
      </button>
    </section>
  );
}

/** Un final sin más que hacer con este enlace: el título (recibe el foco) y las salidas. */
export function SinSalidaPorElEnlace({ titulo, refTitulo, children }: { titulo: string; refTitulo: Ref<HTMLHeadingElement>; children: ReactNode }) {
  return (
    <section className="reserva-paso">
      <h2 ref={refTitulo} tabIndex={-1} className="reserva-titulo">
        {titulo}
      </h2>
      {children}
    </section>
  );
}
