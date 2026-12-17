/**
 * Versión de la política de privacidad vigente. Es el único lugar donde se escribe y la muestra la página de privacidad.
 * El web-backend la compara con la suya (`web_backend/politica.py`, `VERSION_POLITICA`) al reservar: con otra versión
 * responde 409 `politica_desactualizada`, y al aceptar guarda `politica_version` en la ficha (ARCHITECTURE.md §2.12).
 * Al reemplazar el texto provisorio por la política redactada, se cambia en los dos lugares; un test de pytest los
 * compara.
 */
export const VERSION_POLITICA = "provisoria-1";
