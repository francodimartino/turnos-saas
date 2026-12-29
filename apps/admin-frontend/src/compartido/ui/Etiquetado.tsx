import { useId, type ReactNode } from "react";

/** Atributos que vinculan un control con su etiqueta, su ayuda y su error. */
export interface AtributosDeControl {
  id: string;
  "aria-describedby": string | undefined;
  "aria-invalid": true | undefined;
}

export interface PropsDeEtiquetado {
  etiqueta: string;
  ayuda?: string | undefined;
  error?: string | undefined;
}

/** Etiqueta, control, ayuda y error pegado al campo: la base de `Campo` y `Select`. */
export function Etiquetado({ etiqueta, ayuda, error, children }: PropsDeEtiquetado & { children: (atributos: AtributosDeControl) => ReactNode }) {
  const id = useId();
  const idAyuda = `${id}-ayuda`;
  const idError = `${id}-error`;
  const descripcion = [ayuda ? idAyuda : null, error ? idError : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className="ui-campo">
      <label className="ui-etiqueta" htmlFor={id}>
        {etiqueta}
      </label>
      {children({ id, "aria-describedby": descripcion, "aria-invalid": error ? true : undefined })}
      {ayuda && (
        <small id={idAyuda} className="ui-ayuda">
          {ayuda}
        </small>
      )}
      {error && (
        <p id={idError} className="ui-error-campo" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
