"""Versión vigente de la política de privacidad que la persona acepta al reservar (ARCHITECTURE.md §2.12).

La política se muestra en el frontend de la web, que declara su versión en `apps/web-frontend/src/politica.ts`
(`VERSION_POLITICA`). Este servicio la compara con la que manda el cliente al reservar y la guarda en la ficha
(`end_customers.politica_version`). Los dos valores tienen que ser el mismo: un test los compara. Al publicar una
política nueva se cambia en los dos lugares y cada persona la vuelve a aceptar en su próxima reserva.
"""

VERSION_POLITICA = "provisoria-1"
# Largo máximo de la columna (`end_customers_politica_version_largo`).
MAX_LARGO_VERSION = 50
