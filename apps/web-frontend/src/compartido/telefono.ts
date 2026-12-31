/**
 * Teléfono a E.164 con las mismas reglas que el servidor (`turnos_telefonos.normalizar_e164`), para avisar de un número
 * inválido antes de enviar y mandar siempre la forma canónica. Mercado: Argentina.
 *
 * - Con `+` o con `00` el número se toma como viene (8 a 15 dígitos, sin empezar con 0).
 * - Sin `+` ni `00` se asume Argentina; `54` con 12 o 13 dígitos se trata como internacional.
 * - Todo número argentino queda como celular: `+549` + 10 dígitos. Se aceptan el `0` de troncal, el `15` entre el área y
 *   el abonado, el `9` ya presente y su ausencia.
 * - Separadores permitidos: espacios, guiones, puntos y paréntesis. Cualquier otro carácter es inválido.
 */

const PERMITIDO = /^\+?[0-9\s().-]+$/;
const SEPARADORES = /[\s().+-]/g;
const MIN_DIGITOS = 8;
const MAX_DIGITOS = 15;

function celularArgentino(nacional: string): string | null {
  let n = nacional;
  if (n.startsWith("0")) n = n.slice(1); // el 0 de troncal
  if (n.length === 12) {
    // área + 15 + abonado
    const candidatas = n.startsWith("11") ? [2] : [3, 4];
    let ok = false;
    for (const area of candidatas) {
      if ("123".includes(n[0] ?? "") && n.slice(area, area + 2) === "15") {
        n = n.slice(0, area) + n.slice(area + 2);
        ok = true;
        break;
      }
    }
    if (!ok) return null;
  } else if (n.length === 11 && n.startsWith("9")) {
    n = n.slice(1);
  }
  if (n.length !== 10 || !"123".includes(n[0] ?? "")) return null;
  return `+549${n}`;
}

/** El teléfono en E.164 (`+5491155500101`) o `null` si no se puede interpretar sin adivinar. */
export function normalizarTelefono(entrada: string): string | null {
  const texto = entrada.trim();
  if (texto === "" || !PERMITIDO.test(texto) || texto.slice(1).includes("+")) return null;
  let digitos = texto.replace(SEPARADORES, "");
  let internacional = texto.startsWith("+");
  if (!internacional && digitos.startsWith("00")) {
    digitos = digitos.slice(2);
    internacional = true;
  }
  if (!internacional && digitos.startsWith("54") && (digitos.length === 12 || digitos.length === 13)) internacional = true;
  if (internacional) {
    if (digitos.startsWith("54")) return celularArgentino(digitos.slice(2));
    if (digitos.length < MIN_DIGITOS || digitos.length > MAX_DIGITOS || digitos.startsWith("0")) return null;
    return `+${digitos}`;
  }
  return celularArgentino(digitos);
}
