/**
 * La espera dibujada con la forma de lo que va a llegar (complemento 1, punto 11): bloques que aparecen recién si tarda más
 * de 300 ms; el texto es para quien usa lector de pantalla.
 */
export function Cargando({ texto, bloques }: { texto: string; bloques: readonly string[] }) {
  return (
    <div role="status" aria-busy="true" className="espera-cargando">
      <span className="solo-lectores">{texto}</span>
      {bloques.map((forma, i) => (
        <span key={i} className={`esqueleto espera-bloque-${forma}`} aria-hidden="true" />
      ))}
    </div>
  );
}
