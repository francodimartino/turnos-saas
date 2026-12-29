/** Une las clases de un componente con las que agrega quien lo usa. */
export function clases(...nombres: (string | false | null | undefined)[]): string {
  return nombres.filter(Boolean).join(" ");
}
