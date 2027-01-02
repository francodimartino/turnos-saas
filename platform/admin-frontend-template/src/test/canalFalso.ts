/**
 * `BroadcastChannel` de prueba: los mensajes quedan en cola hasta `entregar()`, así se puede observar a una pestaña
 * antes de que le llegue el aviso, o hacer que nunca le llegue (como a una pestaña dormida).
 */
const abiertos: CanalFalso[] = [];
const cola: { de: CanalFalso; dato: unknown }[] = [];

class CanalFalso extends EventTarget {
  readonly name: string;

  constructor(name: string) {
    super();
    this.name = name;
    abiertos.push(this);
  }

  postMessage(dato: unknown): void {
    cola.push({ de: this, dato });
  }
}

export const enviados: unknown[] = [];

export function instalarCanal(): void {
  Object.defineProperty(globalThis, "BroadcastChannel", { value: CanalFalso, writable: true, configurable: true });
}

export function entregar(): void {
  for (const { de, dato } of cola.splice(0)) {
    enviados.push(dato);
    for (const c of abiertos) if (c !== de && c.name === de.name) c.dispatchEvent(new MessageEvent("message", { data: dato }));
  }
}

export function vaciarCanal(): void {
  cola.length = 0;
  enviados.length = 0;
}
