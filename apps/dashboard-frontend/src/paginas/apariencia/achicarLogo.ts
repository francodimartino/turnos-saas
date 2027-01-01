/**
 * Achica en el navegador un logo de más de `LADO_MAXIMO_SUBIDA_PX` antes de subirlo: el servidor no acepta nada mayor,
 * porque abrir una imagen grande le cuesta mucha memoria. La persona puede elegir lo mismo que antes, hasta
 * `LADO_MAXIMO_ELEGIBLE_PX` de lado.
 */
import { TAMANO_MAXIMO_LOGO } from "./validaciones";

/** El mismo tope que aplica el servidor (`LADO_MAXIMO_PX`). */
export const LADO_MAXIMO_SUBIDA_PX = 2048;
const LADO_MAXIMO_ELEGIBLE_PX = 4096;
const LADO_MINIMO_PX = 64;
const CALIDAD_INICIAL = 0.95;
const CALIDAD_MINIMA = 0.5;

/** El formato sale de los primeros bytes, como en el servidor: el nombre del archivo puede no corresponder. */
async function formatoDe(archivo: Blob): Promise<"image/png" | "image/jpeg" | "image/webp"> {
  const inicio = new Uint8Array(await archivo.slice(0, 12).arrayBuffer());
  if (inicio[0] === 0xff && inicio[1] === 0xd8) return "image/jpeg";
  if (inicio[0] === 0x52 && inicio[8] === 0x57) return "image/webp";
  return "image/png";
}

/** La imagen decodificada y ya girada según la foto; `null` si este navegador no puede abrirla. */
async function abrir(archivo: Blob): Promise<ImageBitmap | null> {
  if (typeof createImageBitmap !== "function") return null;
  try {
    // Sin convertir el perfil de color: el servidor tampoco lo hace, y así el logo publicado no cambia de tono.
    return await createImageBitmap(archivo, { imageOrientation: "from-image", colorSpaceConversion: "none" });
  } catch {
    return null;
  }
}

function dibujar(imagen: ImageBitmap, ancho: number, alto: number, tipo: string, calidad: number): Promise<Blob> {
  const lienzo = document.createElement("canvas");
  lienzo.width = ancho;
  lienzo.height = alto;
  const contexto = lienzo.getContext("2d");
  if (contexto === null) return Promise.reject(new Error("sin lienzo"));
  contexto.imageSmoothingQuality = "high";
  contexto.drawImage(imagen, 0, 0, ancho, alto);
  return new Promise((resolver, rechazar) => {
    lienzo.toBlob((salida) => (salida === null ? rechazar(new Error("sin imagen")) : resolver(salida)), tipo, calidad);
  });
}

/**
 * El archivo que hay que subir: el mismo si ya entra, o una copia de hasta 2048 px de lado que además pesa hasta 1 MB.
 * Si el navegador no puede ni abrirlo, también el mismo, y decide el servidor. Lanza si hay que achicarlo y no puede.
 */
export async function achicarLogo(archivo: Blob): Promise<Blob> {
  const imagen = await abrir(archivo);
  if (imagen === null) return archivo;
  try {
    const mayor = Math.max(imagen.width, imagen.height);
    // Lo que pasa el tope de siempre va como está: lo rechaza el servidor con su respuesta de siempre.
    if (mayor <= LADO_MAXIMO_SUBIDA_PX || mayor > LADO_MAXIMO_ELEGIBLE_PX) return archivo;
    const tipo = await formatoDe(archivo);
    let lado = LADO_MAXIMO_SUBIDA_PX;
    let calidad = CALIDAD_INICIAL;
    while (lado >= LADO_MINIMO_PX) {
      const medida = (original: number) => Math.max(1, Math.round((original * lado) / mayor));
      const salida = await dibujar(imagen, medida(imagen.width), medida(imagen.height), tipo, calidad);
      if (salida.size <= TAMANO_MAXIMO_LOGO) return salida;
      // Igual que el servidor: primero baja la calidad (JPG y WebP) y después las dimensiones.
      if (salida.type !== "image/png" && calidad > CALIDAD_MINIMA) calidad -= 0.15;
      else lado = Math.floor((lado * 3) / 4);
    }
    throw new Error("no entra");
  } finally {
    imagen.close();
  }
}
