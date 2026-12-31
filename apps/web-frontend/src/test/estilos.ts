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

/** El ancho por defecto de las pruebas: un celular. */
export const CELULAR = 390;

let ancho = CELULAR;
const hojas = new Map<Element, string>();

/** Si una condición de `@media` vale con ese ancho. Lo que no se sabe resolver es un error: nunca se ignora en silencio. */
function vale(condicion: string, anchoDePantalla: number): boolean {
  if (condicion === "screen" || condicion === "all") return true;
  if (condicion === "(prefers-reduced-motion: reduce)") return false;
  if (condicion === "(prefers-reduced-motion: no-preference)") return true;
  const medida = /^\((min|max)-width:\s*([\d.]+)(px|rem|em)\)$/.exec(condicion);
  if (!medida) throw new Error(`No sé resolver la condición de @media "${condicion}"`);
  // En una consulta de medios, `rem` y `em` son siempre 16 px.
  const limite = Number(medida[2]) * (medida[3] === "px" ? 1 : 16);
  return medida[1] === "min" ? anchoDePantalla >= limite : anchoDePantalla <= limite;
}

/** La hoja como la vería una pantalla de ese ancho: cada `@media` queda reemplazado por su contenido o se quita. */
export function resolverMedios(css: string, anchoDePantalla: number): string {
  const texto = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const otra = /@(container|supports|import)\b/.exec(texto);
  if (otra) throw new Error(`No sé resolver "${otra[0]}" en una hoja de estilos de prueba`);
  let salida = "";
  let desde = 0;
  for (let inicio = texto.indexOf("@media"); inicio >= 0; inicio = texto.indexOf("@media", desde)) {
    const abre = texto.indexOf("{", inicio);
    let cierra = abre + 1;
    for (let nivel = 1; nivel > 0; cierra++) {
      if (abre < 0 || cierra >= texto.length) throw new Error("Hay un @media sin cerrar");
      if (texto[cierra] === "{") nivel++;
      if (texto[cierra] === "}") nivel--;
    }
    const aplica = texto
      .slice(inicio + "@media".length, abre)
      .split(",")
      // Se evalúan todas las condiciones, para que una desconocida falle aunque otra ya decida.
      .map((grupo) => grupo.trim().split(/\s+and\s+/).map((c) => vale(c, anchoDePantalla)).every(Boolean))
      .some(Boolean);
    salida += texto.slice(desde, inicio) + (aplica ? resolverMedios(texto.slice(abre + 1, cierra - 1), anchoDePantalla) : "");
    desde = cierra;
  }
  return salida + texto.slice(desde);
}

/**
 * Toda prueba que carga CSS lo escribe con esto. jsdom evalúa los `@media` contra una ventana fija de 1024 px (o no los
 * aplica, según la versión), así que se resuelven acá con el ancho de la pantalla que la prueba simula.
 */
export function escribirHoja(hoja: Element, css: string): void {
  hojas.set(hoja, css);
  hoja.textContent = resolverMedios(css, ancho);
}

/** Cambia el ancho simulado y vuelve a escribir las hojas ya cargadas. */
export function fijarAncho(px: number): void {
  ancho = px;
  for (const [hoja, css] of hojas) hoja.textContent = resolverMedios(css, ancho);
}
