import { clases } from "../../../../compartido/ui/clases";
import "./talon.css";

const TEXTOS = {
  agendado: "AGENDADO",
  "en-espera": "EN ESPERA",
  hecho: "HECHO",
  confirmado: "CONFIRMADO",
  cancelado: "CANCELADO",
  "no-salio": "NO SALIÓ",
} as const;

export type TipoDeSello = keyof typeof TEXTOS;

/**
 * El sello del talón. Solo se monta cuando el servidor confirmó lo que dice; quien lo contiene (`Talon`) es la región
 * que lo anuncia. `en-espera` lleva el borde punteado.
 */
export function Sello({ tipo, className }: { tipo: TipoDeSello; className?: string }) {
  return <span className={clases("cliente-sello", `cliente-sello-${tipo}`, className)}>{TEXTOS[tipo]}</span>;
}
