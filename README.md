# turnos-saas

Gestión de turnos para estéticas y peluquerías (SaaS multi-tenant). El diseño completo está en [`ARCHITECTURE.md`](ARCHITECTURE.md); lo pendiente de definir, en [`PENDIENTESPORDEFINICION.md`](PENDIENTESPORDEFINICION.md). Convenciones de trabajo: [`AGENTS.md`](AGENTS.md).

## Estado

El proyecto ya tiene código de producto:

- `apps/`: `dashboard-backend`, `admin-backend` y `web-backend` (FastAPI; el último es el servicio público de la web de reservas, `agendemos.ar/<slug>`: página del negocio, horarios libres, acceso por código enviado por email, reservar, anotarse en la lista de espera, ver, cancelar y mover los turnos propios, y ver y borrar los datos propios), `bot` (webhooks de Telegram y WhatsApp), `dashboard-frontend`, `admin-frontend` y `web-frontend` (Vite + React + TypeScript; el último es la web pública de reservas), `enviador` (servicio siempre activo que procesa el outbox: envía los avisos por Telegram y email y sincroniza Google Calendar de los turnos que cambia la web), `jobs` (purga diaria y vencimiento de turnos y cambios de horario cada 15 minutos, que encola los avisos) y `shared` (código común: dominio de turnos, email, almacenamiento del logo, sesión, configuración y demás paquetes `turnos_*`).
- `platform/`: paquetes Python `platform_*` (tenancy, auth, secretos, admin, auditoría, notificaciones, calendario; el cobro está previsto, sin paquete todavía), templates SQL con sus tests pgTAP de aislamiento y la plantilla del frontend admin (copia de `apps/admin-frontend`, que es la fuente; se regenera con `python scripts/sincronizar_admin_frontend.py` y un test del CI falla si difieren).
- `supabase/migrations/`: migraciones SQL de la base (plataforma, dominio de turnos y las que conectan ambos).
- Lo que entra de afuera (updates de Telegram, respuestas de Google y `params` del outbox) se valida con esquemas Pydantic; una entrada inválida se descarta con registro y nunca termina en un 500 (`ARCHITECTURE.md` §6.4).
- `tests/`: pytest (unitarios y de integración contra Supabase local); el CI además corre pgTAP, lint, tipos y el escaneo de secretos.

El panel de cada negocio permite recuperar la contraseña olvidada por email; la plantilla y las URL que hay que configurar en Supabase Auth están en [`docs/deploy.md`](docs/deploy.md).

## Cómo seguir

- Probar la app completa en tu máquina (Docker Desktop): `python scripts/local.py up`; guía en [`docs/local.md`](docs/local.md).
- Verificar antes de abrir una PR: `python scripts/verificar.py tests` (ruff, mypy, pytest y tests de los frontends).
- `scripts/local.py` levanta el backend de la web de reservas (sin correo), pero no su pantalla ni el enviador: se corren a mano con los `.env.example` de `apps/web-backend`, `apps/web-frontend` y `apps/enviador` (comandos en [`AGENTS.md`](AGENTS.md), sección Comandos; el detalle del frontend, en [`apps/web-frontend/README.md`](apps/web-frontend/README.md)).
- Desplegar a producción: [`docs/deploy.md`](docs/deploy.md).
