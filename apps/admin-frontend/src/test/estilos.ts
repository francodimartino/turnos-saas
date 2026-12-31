/**
 * Para las pruebas de estilos: el valor de una propiedad como lo pinta el navegador, con las `var()` resueltas, los `rem`
 * en píxeles y los colores hexadecimales como `rgb()`. jsdom hace esas cuentas o devuelve el texto declarado según la
 * versión y la propiedad; con esto la prueba vale en los dos casos.
 */

/** Tamaño de letra de la raíz en píxeles: lo que mide un `rem`. */
export function pixelesDeRaiz(): number {
  const letra = getComputedStyle(document.documentElement).fontSize;
  return parseFloat(letra) * (letra.endsWith("rem") ? 16 : 1) || 16;
}

export function calculado(elemento: Element, propiedad: string): string {
  const estilo = getComputedStyle(elemento);
  const raiz = getComputedStyle(document.documentElement);
  let valor = estilo.getPropertyValue(propiedad).trim();
  for (let v; (v = /var\((--[\w-]+)(?:,\s*([^()]*))?\)/.exec(valor)); ) {
    const de = estilo.getPropertyValue(v[1]!) || raiz.getPropertyValue(v[1]!) || (v[2] ?? "");
    valor = valor.replace(v[0], de.trim());
  }
  const rem = /^([\d.]+)rem$/.exec(valor);
  if (rem) return `${parseFloat(rem[1]!) * pixelesDeRaiz()}px`;
  const hex = /^#([\da-f]{2})([\da-f]{2})([\da-f]{2})$/i.exec(valor);
  return hex ? `rgb(${hex.slice(1).map((c) => parseInt(c, 16)).join(", ")})` : valor;
}

/** La medida en píxeles, o 0 si no lo es (`auto`, un porcentaje o nada). */
export function pixeles(elemento: Element, propiedad: "min-height" | "min-width"): number {
  const medida = /^([\d.]+)px$/.exec(calculado(elemento, propiedad));
  return medida ? Number(medida[1]) : 0;
}

/** El color de fondo, lo haya declarado la hoja con `background-color` o con `background`. */
export function fondo(elemento: Element): string {
  const color = calculado(elemento, "background-color");
  return color === "" || color === "rgba(0, 0, 0, 0)" ? calculado(elemento, "background") : color;
}
