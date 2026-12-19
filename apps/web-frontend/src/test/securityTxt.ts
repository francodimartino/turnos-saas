/** Validación de un `security.txt` (RFC 9116). Nunca lanza: devuelve la lista de problemas encontrados. */

export const DIAS_MINIMOS_DE_VIGENCIA = 60;
const MS_POR_DIA = 24 * 60 * 60 * 1000;

export type CamposSecurityTxt = Map<string, string[]>;

export function leerCampos(texto: string): CamposSecurityTxt {
  const campos: CamposSecurityTxt = new Map();
  for (const linea of texto.split(/\r?\n/)) {
    const limpia = linea.trim();
    if (limpia === "" || limpia.startsWith("#")) continue;
    const separador = limpia.indexOf(":");
    if (separador <= 0) continue;
    const nombre = limpia.slice(0, separador).trim().toLowerCase();
    const valor = limpia.slice(separador + 1).trim();
    campos.set(nombre, [...(campos.get(nombre) ?? []), valor]);
  }
  return campos;
}

export function validarSecurityTxt(texto: string, ahora: Date): string[] {
  const problemas: string[] = [];
  const campos = leerCampos(texto);

  const contactos = (campos.get("contact") ?? []).filter((v) => v !== "");
  if (contactos.length === 0) problemas.push("falta Contact");
  for (const c of contactos) {
    if (!/^(mailto:[^\s@]+@[^\s@]+\.[^\s@]+|https:\/\/\S+|tel:\+?[0-9]+)$/.test(c)) {
      problemas.push(`Contact inválido: ${c}`);
    }
  }
  if (new Set(contactos).size !== contactos.length) problemas.push("Contact duplicado");

  const vencimientos = campos.get("expires") ?? [];
  if (vencimientos.length === 0) problemas.push("falta Expires");
  if (vencimientos.length > 1) problemas.push("Expires debe aparecer una sola vez");
  const crudo = vencimientos[0];
  if (crudo !== undefined) {
    const vence = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$/.test(crudo)
      ? new Date(crudo)
      : new Date(Number.NaN);
    if (Number.isNaN(vence.getTime())) problemas.push(`Expires inválido: ${crudo}`);
    else if (vence.getTime() - ahora.getTime() < DIAS_MINIMOS_DE_VIGENCIA * MS_POR_DIA) {
      problemas.push(`Expires vence en menos de ${DIAS_MINIMOS_DE_VIGENCIA} días: ${crudo}`);
    }
  }

  const idiomas = campos.get("preferred-languages") ?? [];
  if (idiomas.length === 0) problemas.push("falta Preferred-Languages");
  if (idiomas.length > 1) problemas.push("Preferred-Languages debe aparecer una sola vez");
  const lista = (idiomas[0] ?? "").split(",").map((i) => i.trim());
  if (idiomas.length > 0 && lista.some((i) => !/^[a-zA-Z]{2,3}(-[a-zA-Z0-9]+)*$/.test(i))) {
    problemas.push(`Preferred-Languages inválido: ${idiomas[0]}`);
  }
  return problemas;
}
