import type { ReactNode } from "react";
import { MarcaAdmin } from "./MarcaAdmin";

/** Pantallas de antes de entrar al panel: la marca arriba, una tarjeta y sin menú. */
export function PaginaDeIngreso({ children }: { children: ReactNode }) {
  return (
    <main className="ingreso">
      <MarcaAdmin />
      <div className="ingreso-tarjeta">{children}</div>
    </main>
  );
}
