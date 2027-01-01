import "./quienAtiende.css";

/** El turno pasó a otra persona. Lo dice hasta que pasa el turno (el servidor deja de mandar quién atendía antes). */
export function CambioDeQuienAtiende({ antes, ahora }: { antes: string | null | undefined; ahora: string }) {
  if (!antes) return null;
  return (
    <div className="cambio-de-quien-atiende">
      <p>
        <strong>Cambió quién te atiende.</strong>
      </p>
      <p>
        {antes} ya no atiende. Ahora es con {ahora}.
      </p>
    </div>
  );
}

/** Quien lo tiene dejó de atender y todavía no se resolvió: online no se puede cambiar. */
export function YaNoAtiende({ nombre }: { nombre: string }) {
  return <p role="status">{nombre} ya no atiende. Para cambiarlo, escribile al local.</p>;
}
