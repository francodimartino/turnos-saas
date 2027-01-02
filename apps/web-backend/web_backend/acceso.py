"""Acceso de clientes por código enviado a su email (ARCHITECTURE.md §2.12): sin FastAPI.

  pedir_codigo     genera el código, guarda solo su hash y respeta los topes por email y por IP
  verificar_codigo gasta un intento, compara en tiempo constante y, si coincide, crea la sesión (y la ficha si falta);
                   una misma IP no puede gastar más de unos pocos de los intentos de un código ni muchos por hora
  sesion_vigente   la sesión de un token, si no está revocada ni vencida
  cerrar_sesion    revoca la sesión al instante
  reautenticar     canjea un código nuevo en una sesión abierta y renueva su verificación reciente

El código para cambiar el email de una ficha sale de `pedir_codigo` con `ficha_de_cambio` y lo canjea `cambio_email`.

Cada función recibe la conexión de la transacción del negocio ya abierta (`app.current_tenant_id` fijado) y nunca llama
a un servicio externo: el envío del email y la verificación del captcha los hace quien llama, fuera de la transacción.

Nada de lo que identifica a la persona se guarda en claro: el email y la IP se guardan como HMAC-SHA-256 con la
clave del servicio (`WEB_CLAVE_HMAC`, que la base no ve), igual que el código; el token de la cookie, de 256 bits
aleatorios, solo como SHA-256. Cada hash lleva su propio dominio y el negocio, así el mismo valor no coincide entre
usos ni entre negocios (la única excepción es el email del tope general entre negocios: lleva su propio dominio y no
el negocio, justamente para poder sumarlo, y no coincide con ningún otro hash). El código usa `secrets` y se compara
con `hmac.compare_digest`; si no hay un código para comparar, igual se compara contra uno de relleno, para que la
respuesta no dependa de si el email pidió un código.

Cada escritura deja su fila de `audit_log` por `write_audit_log` (el actor `web` y el negocio salen del rol y del
contexto de la transacción, no de un parámetro); la metadata nunca lleva email, IP, código ni token.
"""

import hashlib
import hmac
import logging
import math
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any

from platform_audit import registrar

from web_backend import consultas_acceso as sql
from web_backend import consultas_datos as sql_datos

_log = logging.getLogger(__name__)

LARGO_CODIGO = 6
MAX_INTENTOS = 5
MIN_LARGO_EMAIL = 3
MAX_LARGO_EMAIL = 254
BYTES_TOKEN = 32
VIGENCIA_CODIGO_MIN = 10
# La sesión vence a los 14 días sin uso o a los 30 desde que se creó (la cookie dura lo mismo que el máximo).
INACTIVIDAD_SESION_SEG = 14 * 24 * 3600
VIGENCIA_SESION_SEG = 30 * 24 * 3600
# Ver o borrar los propios datos exige un código verificado hace menos de este tiempo (el del ingreso o el de la última
# re-autenticación): con exactamente 10 minutos ya no vale.
VIGENCIA_VERIFICACION_SEG = VIGENCIA_CODIGO_MIN * 60
IP_DESCONOCIDA = "desconocida"
# Los topes por email cuentan en ventanas de 15 minutos. Es la ventana del tope, no un máximo del bloqueo: quien conoce
# el email de otra persona y sigue pidiendo códigos a su nombre la deja sin códigos nuevos mientras sigan los pedidos.
# Los topes por IP y el del servicio siguen siendo por hora.
VENTANA_EMAIL_SEG = 15 * 60

# Mismo formato que el check `end_customers_email_formato` y que el alta manual del dashboard.
_FORMA_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
# Un token bien formado: 32 bytes en base64 url-safe sin relleno (43 caracteres).
PATRON_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_HASH_DE_RELLENO = "0" * 64

AUDIT_CODIGO_PEDIDO = "web_codigo_pedido"
AUDIT_CODIGO_FALLIDO = "web_codigo_fallido"
AUDIT_CODIGO_USADO = "web_codigo_usado"
AUDIT_FICHA_CREADA = "web_ficha_creada"
AUDIT_CANAL_EMAIL_VERIFICADO = "web_canal_email_verificado"
AUDIT_SESION_CREADA = "web_sesion_creada"
AUDIT_SESION_CERRADA = "web_sesion_cerrada"
AUDIT_SESION_REAUTENTICADA = "web_sesion_reautenticada"
AUDIT_CODIGOS_VINCULADOS = "web_codigos_vinculados"


class ErrorEmailInvalido(ValueError):
    """El email no tiene forma de email. El mensaje no incluye el valor."""


class TopeExcedido(Exception):
    """Se pasó un tope de pedidos de código. No dice cuál (email o IP) ni cuántos se pidieron."""

    def __init__(self, espera_seg: int) -> None:
        super().__init__("tope de pedidos de código excedido")
        self.espera_seg = espera_seg


class TopeDelServicioExcedido(TopeExcedido):
    """Se llenó el tope de códigos del servicio entero en la última hora, sea cual sea el email y el negocio."""


class TopeDeFallosExcedido(Exception):
    """Una IP se pasó de los intentos fallidos de canje. No dice cuál de los dos topes ni si había un código."""

    def __init__(self, espera_seg: int) -> None:
        super().__init__("tope de intentos fallidos de canje excedido")
        self.espera_seg = espera_seg


@dataclass(frozen=True)
class LimitesDeCodigos:
    """Pedidos de código que admite la última hora: por email y por IP en un negocio, y por email en todos juntos."""

    por_email: int
    por_ip: int
    por_email_total: int
    # Códigos que admite el servicio entero por hora, sumando todos los emails y negocios (protege la cuota del
    # enviador).
    por_servicio: int = 500


@dataclass(frozen=True)
class LimitesDeFallos:
    """Intentos fallidos que admite una misma IP: sobre el código vigente de un email y por hora y negocio."""

    por_codigo: int
    por_hora: int


@dataclass(frozen=True)
class CodigoPedido:
    """Un pedido registrado: su id (para descartarlo si el envío falla) y el código en claro, para enviarlo."""

    id: uuid.UUID
    codigo: str


@dataclass(frozen=True)
class SesionNueva:
    token: str
    expira_en_seg: int
    end_customer_id: uuid.UUID


@dataclass(frozen=True)
class SesionVigente:
    id: uuid.UUID
    end_customer_id: uuid.UUID
    expira_en_seg: int
    verificada_hace_seg: int


def normalizar_email(valor: str) -> str:
    """Recorta y pasa a minúsculas; rechaza lo que no es un email aceptable (largo, forma, no ASCII, controles)."""
    email = valor.strip().lower()
    if (
        not email.isascii()
        or any(ord(c) < 32 or ord(c) == 127 for c in email)
        or not MIN_LARGO_EMAIL <= len(email) <= MAX_LARGO_EMAIL
        or _FORMA_EMAIL.fullmatch(email) is None
    ):
        raise ErrorEmailInvalido("El email no es válido")
    return email


# Dominios de Gmail: el buzón es el mismo con cualquiera de los dos y los puntos del nombre no cuentan.
_DOMINIOS_GMAIL = frozenset({"gmail.com", "googlemail.com"})


def email_alias(valor: str) -> str:
    """El buzón "de fondo" de un email, solo para contar los topes: lo que escribe una persona con alias es uno solo.

    Minúsculas y sin espacios; en todos los dominios se descarta desde el primer `+` del nombre (`juan+1@x.com` es
    `juan@x.com`); en `gmail.com` y `googlemail.com` (que cuentan como el mismo dominio, `gmail.com`) tampoco cuentan
    los puntos. En otros dominios los puntos se conservan. Si al descartar no queda nombre (`+a@x.com`, `..@gmail.com`)
    se conserva el nombre original en minúsculas: nunca devuelve un nombre vacío ni falla.

    Es una función pura sobre el texto: no valida (eso es `normalizar_email`) y su resultado nunca se guarda ni se usa
    como email de nadie, solo se hashea (`hash_alias`, `hash_email_global`); el email se guarda y se usa tal como lo
    escribió la persona.
    """
    texto = "".join(valor.split()).lower()
    nombre, arroba, dominio = texto.rpartition("@")
    if not arroba:
        return texto
    if dominio in _DOMINIOS_GMAIL:
        dominio = "gmail.com"
    reducido = nombre.partition("+")[0]
    if dominio == "gmail.com":
        reducido = reducido.replace(".", "")
    return f"{reducido or nombre}@{dominio}"


def generar_codigo() -> str:
    """Seis dígitos de un generador criptográfico, con ceros a la izquierda."""
    return f"{secrets.randbelow(10**LARGO_CODIGO):0{LARGO_CODIGO}d}"


def generar_token() -> str:
    return secrets.token_urlsafe(BYTES_TOKEN)


def _hmac(clave: str, dominio: str, *partes: str) -> str:
    mensaje = "\x00".join((dominio, *partes)).encode()
    return hmac.new(clave.encode(), mensaje, hashlib.sha256).hexdigest()


def hash_email(clave: str, tenant_id: uuid.UUID, email: str) -> str:
    return _hmac(clave, "email", str(tenant_id), email)


def hash_alias(clave: str, tenant_id: uuid.UUID, email: str) -> str:
    """El buzón de fondo (`email_alias`) para el tope por email de un negocio; no es la identidad de la persona."""
    return _hmac(clave, "alias", str(tenant_id), email_alias(email))


def _ahora() -> float:
    """El reloj del servicio, en segundos: solo para elegir el período del tope entre negocios (los tests lo fijan)."""
    return time.time()


def periodo_de(instante: float) -> int:
    """El número de la ventana de 15 minutos a la que pertenece un instante (segundos de época)."""
    return int(instante // VENTANA_EMAIL_SEG)


def hash_email_global(clave: str, email: str, periodo: int) -> str:
    """El buzón de fondo para el tope entre negocios en un período de 15 minutos.

    Dominio propio y sin negocio, así no coincide con `hash_email`. Lleva el período: cada ventana cuenta aparte, así la
    base (que cuenta por hora) alcanza para un tope que se renueva cada 15 minutos.
    """
    return _hmac(clave, "email_global", str(periodo), email_alias(email))


def hash_servicio(clave: str) -> str:
    """La clave única del tope del servicio entero: dominio propio, sin email ni negocio."""
    return _hmac(clave, "servicio_global")


def hash_ip(clave: str, tenant_id: uuid.UUID, ip: str) -> str:
    return _hmac(clave, "ip", str(tenant_id), ip)


def hash_codigo(clave: str, tenant_id: uuid.UUID, email: str, codigo: str) -> str:
    return _hmac(clave, "codigo", str(tenant_id), email, codigo)


def hash_email_cambio(clave: str, tenant_id: uuid.UUID, ficha_id: uuid.UUID, email: str) -> str:
    """El email nuevo de un cambio pedido por una ficha. Dominio propio: un código de cambio nunca se encuentra al
    canjear uno de ingreso (ni al revés), y solo lo puede usar la ficha que lo pidió."""
    return _hmac(clave, "email_cambio", str(tenant_id), str(ficha_id), email)


def hash_codigo_cambio(clave: str, tenant_id: uuid.UUID, ficha_id: uuid.UUID, email: str, codigo: str) -> str:
    return _hmac(clave, "codigo_cambio", str(tenant_id), str(ficha_id), email, codigo)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_con_forma_valida(token: str | None) -> bool:
    return token is not None and PATRON_TOKEN.fullmatch(token) is not None


async def _fijar_actor(conn: Any, ficha_id: uuid.UUID | None) -> None:
    """Desde acá las filas de `audit_log` de la transacción llevan a la ficha como actor."""
    if ficha_id is not None:
        await conn.fetchval(sql.SQL_FIJAR_ACTOR, str(ficha_id))


async def _tope_excedido(conn: Any, consulta: str, tenant_id: uuid.UUID, clave: str, limite: int) -> int | None:
    fila = await conn.fetchrow(consulta, tenant_id, clave, limite)
    return None if fila is None else int(fila["espera_seg"])


async def pedir_codigo(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    email: str,
    ip: str,
    clave: str,
    limites: LimitesDeCodigos,
    ficha_de_cambio: uuid.UUID | None = None,
) -> CodigoPedido:
    """Registra un pedido de código y devuelve su id y el código en claro, para que quien llama lo envíe.

    El pedido queda pendiente: no es un código vigente (el anterior sigue valiendo) hasta que quien llama lo envíe y
    lo active con `activar_codigo` en otra transacción. Cuenta en los tres topes (en el del
    email, solo mientras dure el envío).

    Existe o no la ficha del email, el camino es el mismo y siempre deja un código (la primera reserva crea la ficha).
    `TopeExcedido` si el email ya pidió el máximo en los últimos 15 minutos en este negocio o sumando todos, o la IP ya
    pidió el máximo en la última hora; `TopeDelServicioExcedido` si el servicio entero llegó a su máximo por hora. En
    ese caso no se escribe nada y el pedido no cuenta en ningún tope (los generales se consultan y se anotan al final,
    solo si pasaron los otros).

    Con `ficha_de_cambio` el código es para cambiar el email de esa ficha a `email`: cuenta en los mismos topes, queda
    ligado a ella y no se busca de quién es `email` (la respuesta y el trabajo son iguales sea de quien sea).
    """
    email_h = hash_email(clave, tenant_id, email)
    alias_h = hash_alias(clave, tenant_id, email)
    # Una IP desconocida no es una persona: no se cuenta como si lo fuera.
    ip_h = None if ip == IP_DESCONOCIDA else hash_ip(clave, tenant_id, ip)

    # Los dos locks se toman antes de contar, siempre en este orden (buzón y después IP): el mismo orden en todos los
    # pedidos evita el deadlock. Sin el de IP, pedidos simultáneos de una IP con emails distintos pasarían
    # todos el tope.
    await conn.fetchval(sql.SQL_BLOQUEAR_PEDIDOS, f"email:{tenant_id}:{alias_h}")
    if ip_h is not None:
        await conn.fetchval(sql.SQL_BLOQUEAR_PEDIDOS, f"ip:{tenant_id}:{ip_h}")
    # El tope por email cuenta por el buzón de fondo (los alias suman juntos); `email_h` solo sirve para contar los
    # pedidos anteriores a que existiera `alias_hash`.
    fila_email = await conn.fetchrow(sql.SQL_ESPERA_TOPE_EMAIL, tenant_id, alias_h, limites.por_email, email_h)
    esperas = [None if fila_email is None else int(fila_email["espera_seg"])]
    if ip_h is not None:
        esperas.append(await _tope_excedido(conn, sql.SQL_ESPERA_TOPE_IP, tenant_id, ip_h, limites.por_ip))
    excedidas = [e for e in esperas if e is not None]
    if excedidas:
        raise TopeExcedido(max(excedidas))
    # Último lock del pedido (lo toma la función, `global:`): siempre después de los de este negocio.
    ahora = _ahora()
    periodo = periodo_de(ahora)
    general = await conn.fetchrow(
        sql.SQL_TOPE_GLOBAL_EMAIL, hash_email_global(clave, email, periodo), limites.por_email_total
    )
    if not general["admitido"]:
        # El período se renueva solo: la espera (`Retry-After`) es lo que falta para el período siguiente, que se
        # vuelve a llenar si los pedidos siguen.
        raise TopeExcedido(max(1, math.ceil((periodo + 1) * VENTANA_EMAIL_SEG - ahora)))
    # Después, el tope del servicio entero: una sola clave para todos los pedidos, por hora. Va al final para que un
    # pedido rechazado por cualquier otro tope no gaste cupo, y si este lo rechaza la transacción vuelve atrás y
    # deshace el registro del tope entre negocios.
    servicio = await conn.fetchrow(sql.SQL_TOPE_GLOBAL_EMAIL, hash_servicio(clave), limites.por_servicio)
    if not servicio["admitido"]:
        raise TopeDelServicioExcedido(int(servicio["espera_seg"]))

    codigo = generar_codigo()
    if ficha_de_cambio is None:
        ficha = await conn.fetchrow(sql.SQL_FICHA_POR_EMAIL, tenant_id, email)
        ficha_id = None if ficha is None else ficha["id"]
        codigo_h = hash_codigo(clave, tenant_id, email, codigo)
    else:
        ficha_id = ficha_de_cambio
        email_h = hash_email_cambio(clave, tenant_id, ficha_id, email)
        codigo_h = hash_codigo_cambio(clave, tenant_id, ficha_id, email, codigo)
    await _fijar_actor(conn, ficha_id)

    codigo_id = await conn.fetchval(
        sql.SQL_INSERTAR_CODIGO,
        tenant_id,
        email_h,
        codigo_h,
        ip_h,
        ficha_id,
        alias_h,
    )
    await registrar(conn, AUDIT_CODIGO_PEDIDO, "codigos_web", codigo_id)
    return CodigoPedido(id=codigo_id, codigo=codigo)


async def activar_codigo(conn: Any, *, tenant_id: uuid.UUID, codigo_id: uuid.UUID) -> bool:
    """Activa un pedido cuyo código ya se envió: desde acá es el vigente del email y reemplaza al anterior.

    `False` si el pedido ya no existe (la poda lo borró), ya estaba activado o se abandonó: quien llama responde como
    si el envío hubiera fallado, porque el código recibido no serviría.
    """
    fila = await conn.fetchrow(sql.SQL_ACTIVAR_CODIGO, codigo_id, tenant_id)
    return fila is not None


async def abandonar_codigo(conn: Any, *, tenant_id: uuid.UUID, codigo_id: uuid.UUID) -> bool:
    """Marca como abandonado un pedido cuyo envío falló: deja de ocupar un lugar del tope por email enseguida.

    Es una mejora, no una garantía: un pedido que nunca se activa no vale como código, se lo abandone o no. Sigue
    contando para el tope por IP (y el general ya lo anotó): los fallos del proveedor no dan pedidos ilimitados.
    """
    fila = await conn.fetchrow(sql.SQL_ABANDONAR_CODIGO, codigo_id, tenant_id)
    return fila is not None


async def _ficha_del_email(conn: Any, tenant_id: uuid.UUID, email: str) -> tuple[uuid.UUID, bool]:
    """La ficha del email en el negocio y si se creó ahora. Dos verificaciones simultáneas terminan en una sola."""
    fila = await conn.fetchrow(sql.SQL_FICHA_POR_EMAIL, tenant_id, email)
    if fila is not None:
        return fila["id"], False
    creada = await conn.fetchrow(sql.SQL_CREAR_FICHA, tenant_id, email)
    if creada is not None:
        return creada["id"], True
    fila = await conn.fetchrow(sql.SQL_FICHA_POR_EMAIL, tenant_id, email)
    if fila is None:
        # El índice único dice que existe y la búsqueda no la ve: solo pasa si se anonimizó entre medio.
        raise RuntimeError("la ficha del email no se pudo crear ni encontrar")
    return fila["id"], False


async def _esperas_de_fallos(
    conn: Any, tenant_id: uuid.UUID, email_h: str, ip_h: str, limites: LimitesDeFallos
) -> list[int | None]:
    por_codigo = await conn.fetchrow(sql.SQL_ESPERA_TOPE_FALLOS_CODIGO, tenant_id, email_h, ip_h, limites.por_codigo)
    por_hora = await conn.fetchrow(sql.SQL_ESPERA_TOPE_FALLOS_HORA, tenant_id, ip_h, limites.por_hora)
    return [None if f is None else int(f["espera_seg"]) for f in (por_codigo, por_hora)]


async def _canjear_codigo(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    email: str,
    codigo: str,
    clave: str,
    ip: str,
    limites: LimitesDeFallos,
    ajeno: bool = False,
    ficha_de_cambio: uuid.UUID | None = None,
) -> bool:
    """Gasta el código más reciente pedido para el email: `True` solo si es el correcto y queda usado.

    Devuelve `False` por cualquier motivo de rechazo (no hay código, vencido, usado, sin intentos o equivocado): quien
    llama responde siempre lo mismo. Un código equivocado gasta un intento; el sexto ya no se compara. Un código se usa
    una sola vez. No lanza ante un rechazo para que el intento gastado quede confirmado con la transacción.

    Cada rechazo, haya o no un código pedido, deja una fila de fallo de la IP. `TopeDeFallosExcedido` si la IP ya
    falló `limites.por_codigo` veces sobre el código vigente de este email (o la hora, sin código) o `limites.por_hora`
    veces en el negocio: en ese caso no se compara nada, no se gasta ningún intento del código y no se escribe nada.
    Una IP desconocida no es una persona: no se cuenta ni se limita, y valen solo los 5 intentos del código.

    Con `ajeno` el email no es de quien canjea: hace las mismas consultas, el mismo cálculo y el mismo tope que un
    código equivocado sobre un email sin código pedido, pero nunca acepta ni gasta nada (siempre `False`), exista o no
    ese email y tenga o no un código pedido.
    """
    if ficha_de_cambio is None:
        email_h = hash_email(clave, tenant_id, email)
        calculado = hash_codigo(clave, tenant_id, email, codigo)
    else:
        email_h = hash_email_cambio(clave, tenant_id, ficha_de_cambio, email)
        calculado = hash_codigo_cambio(clave, tenant_id, ficha_de_cambio, email, codigo)
    ip_h = None if ip == IP_DESCONOCIDA else hash_ip(clave, tenant_id, ip)
    if ip_h is not None:
        # Un solo lock, tomado antes de contar y de tocar el código, con su propio espacio de claves (`fallos:`): no
        # comparte clave con los de `pedir_codigo` (`email:` e `ip:`, que esta transacción nunca toma), y quien tiene
        # la fila del código la tomó después de este lock, nunca antes: no hay ciclo posible.
        await conn.fetchval(sql.SQL_BLOQUEAR_PEDIDOS, f"fallos:{tenant_id}:{ip_h}")
        excedidas = [e for e in await _esperas_de_fallos(conn, tenant_id, email_h, ip_h, limites) if e is not None]
        if excedidas:
            raise TopeDeFallosExcedido(max(excedidas))

    if await _comparar_y_gastar(conn, tenant_id=tenant_id, email_h=email_h, calculado=calculado, ajeno=ajeno):
        return True
    if ip_h is not None:
        await conn.fetchval(sql.SQL_REGISTRAR_FALLO, tenant_id, email_h, ip_h)
    return False


async def _comparar_y_gastar(
    conn: Any, *, tenant_id: uuid.UUID, email_h: str, calculado: str, ajeno: bool = False
) -> bool:
    fila = await conn.fetchrow(sql.SQL_ULTIMO_CODIGO, tenant_id, email_h)

    if fila is None or ajeno:  # un email ajeno se trata siempre como uno sin código: no se toca el de otra persona
        hmac.compare_digest(calculado, _HASH_DE_RELLENO)  # mismo trabajo que con un código real
        return False
    coincide = hmac.compare_digest(calculado, fila["codigo_hash"])
    if fila["usado"] or fila["vencido"] or fila["intentos"] >= MAX_INTENTOS:
        return False

    await _fijar_actor(conn, fila["end_customer_id"])
    if not coincide:
        gastado = await conn.fetchrow(sql.SQL_SUMAR_INTENTO, fila["id"], tenant_id, MAX_INTENTOS)
        intentos = MAX_INTENTOS if gastado is None else gastado["intentos"]
        await registrar(conn, AUDIT_CODIGO_FALLIDO, "codigos_web", fila["id"], {"intentos": intentos})
        return False

    usado = await conn.fetchrow(sql.SQL_USAR_CODIGO, fila["id"], tenant_id)
    if usado is None:
        return False  # lo usó otra verificación entre medio
    await registrar(conn, AUDIT_CODIGO_USADO, "codigos_web", fila["id"])
    return True


async def verificar_codigo(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    email: str,
    codigo: str,
    clave: str,
    ip: str,
    limites: LimitesDeFallos,
) -> SesionNueva | None:
    """Verifica el código más reciente pedido para el email y, si es correcto, abre la sesión.

    Devuelve `None` por cualquier motivo de rechazo y `TopeDeFallosExcedido` si la IP se pasó de los intentos fallidos
    (ver `_canjear_codigo`). La sesión nueva nace con la verificación de este código como la última.
    """
    if not await _canjear_codigo(
        conn, tenant_id=tenant_id, email=email, codigo=codigo, clave=clave, ip=ip, limites=limites
    ):
        return None

    ficha_id, creada = await _ficha_del_email(conn, tenant_id, email)
    await _fijar_actor(conn, ficha_id)
    if creada:
        await registrar(conn, AUDIT_FICHA_CREADA, "end_customers", ficha_id)
    # Los códigos pedidos antes de que la ficha existiera pasan a ser de ella: el borrado de la ficha los borra.
    ligados = await conn.fetchval(
        sql_datos.SQL_VINCULAR_CODIGOS, tenant_id, hash_email(clave, tenant_id, email), ficha_id
    )
    if ligados:
        await registrar(conn, AUDIT_CODIGOS_VINCULADOS, "end_customers", ficha_id, {"cantidad": int(ligados)})
    canal = await conn.fetchrow(sql.SQL_VERIFICAR_CANAL_EMAIL, tenant_id, ficha_id, email)
    if canal is not None:
        await registrar(conn, AUDIT_CANAL_EMAIL_VERIFICADO, "canales_cliente", canal["id"])
    return await crear_sesion(conn, tenant_id, ficha_id)


async def crear_sesion(conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID) -> SesionNueva:
    """Abre una sesión de la ficha, con una verificación de código recién hecha."""
    token = generar_token()
    sesion = await conn.fetchrow(sql.SQL_CREAR_SESION, tenant_id, ficha_id, hash_token(token))
    await registrar(conn, AUDIT_SESION_CREADA, "sesiones_web", sesion["id"])
    return SesionNueva(token=token, expira_en_seg=VIGENCIA_SESION_SEG, end_customer_id=ficha_id)


async def _renovar_uso(conn: Any, sesion_id: uuid.UUID, tenant_id: uuid.UUID) -> None:
    """Registra el uso de la sesión sin que un fallo de esa escritura tumbe la lectura.

    Va en un savepoint: si el UPDATE falla (base sobrecargada, bloqueo agotado), Postgres deja abortada la transacción
    y el resto del pedido fallaría con un 500. Se deshace el savepoint, se registra el fallo y la sesión sigue valiendo
    para este pedido (ya se comprobó que es vigente); el uso se registrará en la próxima lectura."""
    await conn.execute("savepoint renovar_uso_sesion")
    try:
        await conn.execute(sql.SQL_RENOVAR_USO_SESION, sesion_id, tenant_id)
    except Exception as error:
        await conn.execute("rollback to savepoint renovar_uso_sesion")
        _log.warning("renovacion_de_uso_fallida", extra={"error_tipo": type(error).__name__})
        return
    await conn.execute("release savepoint renovar_uso_sesion")


async def sesion_vigente(conn: Any, tenant_id: uuid.UUID, token: str | None) -> SesionVigente | None:
    """La sesión de un token en este negocio. `None` si el token no existe aquí, está revocado o venció (14 días sin uso
    o 30 desde su creación). Si el último uso tiene más de una hora, lo renueva: a lo sumo una escritura por hora."""
    if not token_con_forma_valida(token):
        return None
    fila = await conn.fetchrow(sql.SQL_SESION_VIGENTE, tenant_id, hash_token(str(token)))
    if fila is None:
        return None
    if fila["renovar"]:
        await _renovar_uso(conn, fila["id"], tenant_id)
    return SesionVigente(
        fila["id"], fila["end_customer_id"], int(fila["expira_en_seg"]), int(fila["verificada_hace_seg"])
    )


def verificacion_reciente(sesion: SesionVigente) -> bool:
    """La sesión verificó un código hace menos de `VIGENCIA_VERIFICACION_SEG`."""
    return sesion.verificada_hace_seg < VIGENCIA_VERIFICACION_SEG


async def cerrar_sesion(conn: Any, tenant_id: uuid.UUID, sesion: SesionVigente) -> None:
    """Revoca la sesión: desde ese instante el token no vale."""
    await _fijar_actor(conn, sesion.end_customer_id)
    revocada = await conn.fetchrow(sql.SQL_REVOCAR_SESION, sesion.id, tenant_id)
    if revocada is not None:
        await registrar(conn, AUDIT_SESION_CERRADA, "sesiones_web", sesion.id)


async def reautenticar(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    sesion: SesionVigente,
    email: str,
    codigo: str,
    clave: str,
    ip: str,
    limites: LimitesDeFallos,
) -> bool:
    """Canjea un código nuevo en una sesión abierta; si es el correcto, su verificación vuelve a ser de ahora.

    El email tiene que ser el de la ficha de la sesión. Con el de otra persona (exista o no) se hace el mismo trabajo
    que con un código equivocado sobre un email sin código pedido, para que ni la respuesta ni el tiempo revelen si
    ese email existe: mismas consultas, mismo tope y un fallo de la IP, pero los códigos de esa otra persona no se
    tocan ni se gastan y nunca se acepta. `False` ante cualquier rechazo y
    `TopeDeFallosExcedido` ante el tope de la IP, igual que `verificar_codigo`: los fallos de las dos vías suman juntos.
    """
    ficha = await conn.fetchrow(sql.SQL_FICHA_POR_EMAIL, tenant_id, email)
    ajeno = ficha is None or ficha["id"] != sesion.end_customer_id
    await _fijar_actor(conn, sesion.end_customer_id)
    if not await _canjear_codigo(
        conn, tenant_id=tenant_id, email=email, codigo=codigo, clave=clave, ip=ip, limites=limites, ajeno=ajeno
    ):
        return False
    renovada = await conn.fetchrow(sql_datos.SQL_MARCAR_VERIFICACION, sesion.id, tenant_id)
    if renovada is None:
        return False  # la sesión se revocó entre medio: el código quedó usado y no se renueva nada
    await registrar(conn, AUDIT_SESION_REAUTENTICADA, "sesiones_web", sesion.id)
    return True
