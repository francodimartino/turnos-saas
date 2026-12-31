"""Doble en memoria de lo que el acceso por código lee y escribe, y dobles de Turnstile y del envío de email.

`EstadoAcceso` devuelve lo mismo que la base real para cada sentencia de `consultas_acceso` (las claves son los
alias del SQL; donde la base da null, `None`) y aplica como la RLS el negocio de la transacción abierta además del
que pasa cada sentencia. La lógica del SQL (conteos por hora, vencimientos, unicidad, grants) no se prueba contra
este doble sino en `test_integracion_acceso`, contra Postgres con el rol `web_reservas`.
"""

import json
import math
import uuid

from web_backend import consultas_acceso as sql
from web_backend import consultas_datos as sql_datos

VENTANA_SEG = 3600
VENTANA_EMAIL_SEG = 15 * 60  # el tope por email de un negocio cuenta en 15 minutos (`consultas_acceso.VENTANA_EMAIL`)
VENTANA_PENDIENTE_SEG = 120
UN_DIA = 86400


class EstadoAcceso:
    def __init__(self) -> None:
        self.codigos: list[dict] = []  # del más viejo al más nuevo
        # Intentos fallidos de canje (`fallos_codigo_web`): una fila por rechazo, con la IP y el email solo como hash.
        self.fallos: list[dict] = []
        # Pedidos admitidos para el tope general por email (`pedidos_codigo_web_global`): sin negocio y sin RLS; la web
        # solo los toca por `registrar_pedido_codigo_global`.
        self.pedidos_globales: list[dict] = []
        self._secuencia = 0  # orden de alta de códigos y fallos (en la base, `created_at`)
        self.fichas: dict[tuple[uuid.UUID, str], uuid.UUID] = {}
        # (negocio, identificador) -> canal de una ficha: el email verificado y, si el test los agrega, los de chat.
        self.canales: dict[tuple[uuid.UUID, str], dict] = {}
        # ficha -> lo que la base guarda además del email (que sale de `fichas`): nombre, teléfono y política aceptada.
        self.datos: dict[uuid.UUID, dict] = {}
        self.anonimizados: list[uuid.UUID] = []
        # Reloj de la base en segundos: el tiempo que "pasó" lo mueve `avanzar`; las marcas de las filas lo usan.
        self.reloj_seg: float = 0.0
        self.sesiones: list[dict] = []
        self.renovaciones = 0  # cuántas veces se escribió el último uso de una sesión
        self.auditoria: list[dict] = []
        self.bloqueos: list[str] = []
        self.candados_ocupados = False  # otra transacción tiene el candado que se intenta
        self.esperados: list[str] = []
        self.orden: list[str] = []  # "lock" y "conteo", en el orden en que ocurren
        self.tenant_del_contexto: str | None = None
        self.actor_del_contexto: str | None = None

    def globales_de_email(self) -> list[dict]:
        """Los pedidos del tope por email entre negocios, sin los del tope del servicio entero (otra clave)."""
        from web_backend import acceso
        from web_backend.tests.soporte import CLAVE_HMAC

        return [p for p in self.pedidos_globales if p["email_hash"] != acceso.hash_servicio(CLAVE_HMAC)]

    def avanzar(self, segundos: float) -> None:
        """Hace pasar tiempo en la base: cambia lo que calcula con `now()` (por ejemplo la edad de la verificación)."""
        self.reloj_seg += segundos

    def agregar_canal(
        self, tenant: uuid.UUID, ficha: uuid.UUID, canal: str, identificador: str, *, verificado: bool
    ) -> None:
        self.canales[(tenant, identificador)] = {
            "ficha": ficha,
            "id": uuid.uuid4(),
            "canal": canal,
            "verificado": verificado,
        }

    # -- contexto de la transacción -------------------------------------------------------------------------------

    def fijar_contexto(self, tenant: str, actor: str) -> None:
        self.tenant_del_contexto = tenant or None
        self.actor_del_contexto = actor or None

    def _visible(self, fila: dict, tenant: uuid.UUID) -> bool:
        """RLS: la fila es del negocio de la transacción y del que pide la sentencia."""
        return fila["tenant_id"] == tenant and str(tenant) == self.tenant_del_contexto

    # -- sentencias -----------------------------------------------------------------------------------------------

    def fetchrow(self, consulta: str, args: tuple):
        if consulta == sql.SQL_ESPERA_TOPE_EMAIL:
            return self._espera(args[:3], "alias_hash", email_hash_anterior=args[3])
        if consulta == sql.SQL_ESPERA_TOPE_IP:
            return self._espera(args, "ip_hash")
        if consulta == sql.SQL_TOPE_GLOBAL_EMAIL:
            return self._registrar_pedido_global(*args)
        if consulta == sql.SQL_ESPERA_TOPE_FALLOS_CODIGO:
            return self._espera_fallos(args, por_codigo=True)
        if consulta == sql.SQL_ESPERA_TOPE_FALLOS_HORA:
            return self._espera_fallos(args, por_codigo=False)
        if consulta == sql.SQL_FICHA_POR_EMAIL:
            ficha = self.fichas.get((args[0], args[1])) if self._contexto_es(args[0]) else None
            return None if ficha is None else {"id": ficha}
        if consulta == sql.SQL_ULTIMO_CODIGO:
            return self._ultimo_codigo(*args)
        if consulta == sql.SQL_ACTIVAR_CODIGO:
            codigo = self._codigo(args[0], args[1])
            if codigo is None or codigo["activado"] or codigo["usado"]:
                return None
            self._secuencia += 1
            codigo["activado"], codigo["seq_activado"] = True, self._secuencia
            return {"id": codigo["id"]}
        if consulta == sql.SQL_ABANDONAR_CODIGO:
            codigo = self._codigo(args[0], args[1])
            if codigo is None or codigo["activado"] or codigo["usado"]:
                return None
            codigo["usado"] = True
            return {"id": codigo["id"]}
        if consulta == sql.SQL_SUMAR_INTENTO:
            codigo = self._codigo(args[0], args[1])
            if codigo is None or codigo["intentos"] >= args[2]:
                return None
            codigo["intentos"] += 1
            return {"intentos": codigo["intentos"]}
        if consulta == sql.SQL_USAR_CODIGO:
            codigo = self._codigo(args[0], args[1])
            if codigo is None or codigo["usado"]:
                return None
            codigo["usado"] = True
            return {"id": codigo["id"]}
        if consulta == sql.SQL_CREAR_FICHA:
            return self._crear_ficha(*args)
        if consulta == sql.SQL_VERIFICAR_CANAL_EMAIL:
            return self._verificar_canal(*args)
        if consulta == sql.SQL_CREAR_SESION:
            return self._crear_sesion(*args)
        if consulta == sql.SQL_SESION_VIGENTE:
            return self._sesion_vigente(*args)
        if consulta == sql.SQL_REVOCAR_SESION:
            return self._revocar(*args)
        if consulta == sql_datos.SQL_BLOQUEAR_SESION:
            sesion_id, tenant = args
            return next(
                (
                    {"id": s["id"]}
                    for s in self.sesiones
                    if s["id"] == sesion_id and self._visible(s, tenant) and not s["revocada"]
                ),
                None,
            )
        if consulta == sql_datos.SQL_DATOS_PROPIOS:
            return self._datos_propios(*args)
        if consulta == sql_datos.SQL_EMAIL_PROPIO:
            return self._email_propio(*args)
        if consulta == sql_datos.SQL_FICHA_PARA_EDITAR:
            return self._datos_propios(*args)
        if consulta == sql_datos.SQL_EMAIL_DE_OTRA_FICHA:
            return self._email_de_otra_ficha(*args)
        if consulta == sql_datos.SQL_MARCAR_VERIFICACION:
            return self._marcar_verificacion(*args)
        return NO_MANEJADA

    def fetch(self, consulta: str, args: tuple):
        if consulta == sql_datos.SQL_CANALES_PROPIOS:
            tenant, ficha = args
            return [
                {"canal": c["canal"], "identificador": identificador, "verificado": c["verificado"]}
                for (t, identificador), c in self.canales.items()
                if t == tenant and c["ficha"] == ficha and self._contexto_es(tenant)
            ]
        return NO_MANEJADA

    def fetchval(self, consulta: str, args: tuple):
        if consulta == sql.SQL_INTENTAR_BLOQUEO:
            if self.candados_ocupados:
                return False
            self.bloqueos.append(args[0])
            self.orden.append("lock")
            return True
        if consulta == sql.SQL_BLOQUEAR_PEDIDOS:
            self.esperados.append(args[0])  # el que hace fila
            self.bloqueos.append(args[0])
            self.orden.append("lock")
            return None
        if consulta == sql.SQL_FIJAR_ACTOR:
            self.actor_del_contexto = args[0] or None
            return None
        if consulta == sql.SQL_INSERTAR_CODIGO:
            return self._insertar_codigo(*args)
        if consulta == sql.SQL_REGISTRAR_FALLO:
            return self._registrar_fallo(*args)
        if consulta == sql_datos.SQL_VINCULAR_CODIGOS:
            return self._vincular_codigos(*args)
        if consulta == sql_datos.SQL_ANONIMIZAR:
            return self._anonimizar(*args)
        if "write_audit_log" in consulta:
            return self._auditar(*args)
        return NO_MANEJADA

    def execute(self, consulta: str, args: tuple) -> None:
        """Las escrituras de la edición de los propios datos (las que no devuelven filas)."""
        if consulta == sql_datos.SQL_EDITAR_NOMBRE_TELEFONO:
            tenant, ficha, nombre, telefono = args
            if self._contexto_es(tenant):
                nuevos = {"nombre": nombre, "telefono": telefono}
                self.datos[ficha].update({k: v for k, v in nuevos.items() if v is not None})
        elif consulta == sql_datos.SQL_CAMBIAR_EMAIL:
            self._cambiar_email(*args)
        elif consulta == sql_datos.SQL_REVOCAR_SESIONES_DE_FICHA:
            tenant, ficha = args
            for s in self.sesiones:
                if s["end_customer_id"] == ficha and self._visible(s, tenant):
                    s["revocada"] = True
        elif consulta == sql_datos.SQL_DESCARTAR_CODIGOS_DE_FICHA:
            tenant, ficha = args
            for c in self.codigos:
                if c["end_customer_id"] == ficha and self._visible(c, tenant):
                    c["usado"] = True

    # -- implementación -------------------------------------------------------------------------------------------

    def _email_de_otra_ficha(self, tenant, ficha, email):
        otra = self.fichas.get((tenant, email))
        canal = self.canales.get((tenant, email))
        ocupado = (otra is not None and otra != ficha) or (canal is not None and canal["ficha"] != ficha)
        return {"ocupado": 1} if ocupado and self._contexto_es(tenant) else None

    def _cambiar_email(self, tenant, ficha, email):
        """El update y el trigger `cierra_acceso_al_cambiar_email` (sesiones y canal del email anterior)."""
        anterior = next((e for (t, e), f in self.fichas.items() if t == tenant and f == ficha), None)
        if not self._contexto_es(tenant):
            return
        if anterior is not None:
            del self.fichas[(tenant, anterior)]
            self.canales.pop((tenant, anterior), None)
            self.sesiones = [s for s in self.sesiones if s["end_customer_id"] != ficha]
        self.fichas[(tenant, email)] = ficha

    def _contexto_es(self, tenant: uuid.UUID) -> bool:
        return str(tenant) == self.tenant_del_contexto

    @staticmethod
    def _cuenta_para_el_email(codigo: dict) -> bool:
        """Activado, o pendiente reciente (un envío en curso): un pendiente abandonado o viejo no cuenta."""
        return codigo["activado"] or (not codigo["usado"] and codigo["edad_seg"] < VENTANA_PENDIENTE_SEG)

    def _espera(self, args: tuple, columna: str, email_hash_anterior: str | None = None):
        self.orden.append("conteo")
        tenant, clave, limite = args
        ventana = VENTANA_SEG if columna == "ip_hash" else VENTANA_EMAIL_SEG
        recientes = sorted(
            (
                c
                for c in self.codigos
                if self._visible(c, tenant)
                and (
                    c[columna] == clave
                    or (
                        email_hash_anterior is not None
                        and c["alias_hash"] is None
                        and c["email_hash"] == email_hash_anterior
                    )
                )
                and c["edad_seg"] < ventana
                and (columna == "ip_hash" or self._cuenta_para_el_email(c))
            ),
            key=lambda c: c["edad_seg"],
        )
        if len(recientes) < limite:
            return None
        return {"espera_seg": max(1, math.ceil(ventana - recientes[limite - 1]["edad_seg"]))}

    def _espera_fallos(self, args: tuple, *, por_codigo: bool):
        """Los dos conteos de intentos fallidos de una IP: sobre el código vigente de un email o por hora y negocio."""
        self.orden.append("conteo")
        if por_codigo:
            tenant, email_hash, ip_hash, limite = args
            codigos = [
                c for c in self.codigos if self._visible(c, tenant) and c["email_hash"] == email_hash and c["activado"]
            ]
            desde = max((c["seq"] for c in codigos), default=0)
        else:
            tenant, ip_hash, limite = args
            email_hash, desde = None, 0
        recientes = sorted(
            (
                f
                for f in self.fallos
                if self._visible(f, tenant)
                and f["ip_hash"] == ip_hash
                and (email_hash is None or f["email_hash"] == email_hash)
                and f["edad_seg"] < VENTANA_SEG
                and f["seq"] > desde
            ),
            key=lambda f: f["edad_seg"],
        )
        if len(recientes) < limite:
            return None
        return {"espera_seg": max(1, math.ceil(VENTANA_SEG - recientes[limite - 1]["edad_seg"]))}

    def _registrar_pedido_global(self, email_hash: str, limite: int):
        """`registrar_pedido_codigo_global`: poda lo de más de una hora, cuenta y, si hay lugar, registra el pedido."""
        self.orden.append("conteo_global")
        self.pedidos_globales = [p for p in self.pedidos_globales if p["edad_seg"] < VENTANA_SEG]
        recientes = sorted(
            (p for p in self.pedidos_globales if p["email_hash"] == email_hash), key=lambda p: p["edad_seg"]
        )
        if len(recientes) >= limite:
            return {"admitido": False, "espera_seg": max(1, math.ceil(VENTANA_SEG - recientes[limite - 1]["edad_seg"]))}
        self.pedidos_globales.append({"email_hash": email_hash, "edad_seg": 0})
        return {"admitido": True, "espera_seg": 0}

    def _registrar_fallo(self, tenant, email_hash, ip_hash):
        if not self._contexto_es(tenant):
            raise PermissionError("la RLS rechaza el alta de otro negocio")
        self._secuencia += 1
        fila = {
            "id": uuid.uuid4(),
            "tenant_id": tenant,
            "email_hash": email_hash,
            "ip_hash": ip_hash,
            "edad_seg": 0,
            "seq": self._secuencia,
        }
        self.fallos.append(fila)
        return fila["id"]

    def _ultimo_codigo(self, tenant: uuid.UUID, email_hash: str):
        propios = [
            c for c in self.codigos if self._visible(c, tenant) and c["email_hash"] == email_hash and c["activado"]
        ]
        if not propios:
            return None
        c = max(propios, key=lambda x: x["seq_activado"])
        return {
            "id": c["id"],
            "codigo_hash": c["codigo_hash"],
            "intentos": c["intentos"],
            "vencido": c["vencido"],
            "usado": c["usado"],
            "end_customer_id": c["end_customer_id"],
        }

    def _codigo(self, codigo_id: uuid.UUID, tenant: uuid.UUID):
        return next((c for c in self.codigos if c["id"] == codigo_id and self._visible(c, tenant)), None)

    def _insertar_codigo(self, tenant, email_hash, codigo_hash, ip_hash, ficha, alias_hash=None):
        if not self._contexto_es(tenant):
            raise PermissionError("la RLS rechaza el alta de otro negocio")
        self._secuencia += 1
        fila = {
            "id": uuid.uuid4(),
            "seq": self._secuencia,
            "tenant_id": tenant,
            "email_hash": email_hash,
            "alias_hash": alias_hash,
            "codigo_hash": codigo_hash,
            "ip_hash": ip_hash,
            "end_customer_id": ficha,
            "intentos": 0,
            "vencido": False,
            "usado": False,
            "activado": False,  # pendiente hasta que el envío salga bien
            "seq_activado": 0,
            "edad_seg": 0,
        }
        self.codigos.append(fila)
        return fila["id"]

    def _crear_ficha(self, tenant, email):
        if (tenant, email) in self.fichas:
            return None
        self.fichas[(tenant, email)] = uuid.uuid4()
        self.datos[self.fichas[(tenant, email)]] = {}
        return {"id": self.fichas[(tenant, email)]}

    def _verificar_canal(self, tenant, ficha, email):
        existente = self.canales.get((tenant, email))
        if existente is not None and existente["ficha"] != ficha:
            return None
        self.canales[(tenant, email)] = {"ficha": ficha, "id": uuid.uuid4(), "canal": "email", "verificado": True}
        return {"id": self.canales[(tenant, email)]["id"]}

    def _crear_sesion(self, tenant, ficha, token_hash):
        if not self._contexto_es(tenant):
            raise PermissionError("la RLS rechaza el alta de otro negocio")
        fila = {
            "id": uuid.uuid4(),
            "tenant_id": tenant,
            "end_customer_id": ficha,
            "token_hash": token_hash,
            "revocada": False,
            "vencida": False,
            "verificada_seg": self.reloj_seg,  # el código del ingreso cuenta como la primera verificación
            "creada_seg": self.reloj_seg,
            "ultimo_uso_seg": self.reloj_seg,
        }
        self.sesiones.append(fila)
        return {"id": fila["id"]}

    def _sesion_vigente(self, tenant, token_hash):
        """`sesion_web_vigente` de la base: sin revocar, menos de 14 días sin uso y menos de 30 desde la creación."""
        for s in self.sesiones:
            if not (self._visible(s, tenant) and s["token_hash"] == token_hash):
                continue
            sin_uso = self.reloj_seg - s["ultimo_uso_seg"]
            antiguedad = self.reloj_seg - s["creada_seg"]
            if s["revocada"] or s["vencida"] or sin_uso >= 14 * UN_DIA or antiguedad >= 30 * UN_DIA:
                return None
            return {
                "id": s["id"],
                "end_customer_id": s["end_customer_id"],
                "expira_en_seg": math.floor(30 * UN_DIA - antiguedad),
                "verificada_hace_seg": math.floor(self.reloj_seg - s["verificada_seg"]),
                "renovar": sin_uso > 3600,
            }
        return None

    def renovar_uso(self, sesion_id, tenant):
        """`SQL_RENOVAR_USO_SESION`: solo si el último uso tiene más de una hora."""
        for s in self.sesiones:
            vencido = self.reloj_seg - s["ultimo_uso_seg"] > 3600
            if s["id"] == sesion_id and self._visible(s, tenant) and not s["revocada"] and vencido:
                s["ultimo_uso_seg"] = self.reloj_seg
                self.renovaciones += 1

    def _marcar_verificacion(self, sesion_id, tenant):
        for s in self.sesiones:
            if s["id"] == sesion_id and self._visible(s, tenant) and not s["revocada"]:
                s["verificada_seg"] = self.reloj_seg
                return {"id": sesion_id}
        return None

    def _datos_propios(self, tenant, ficha):
        if not self._contexto_es(tenant) or ficha not in self.datos or self.datos[ficha].get("borrada"):
            return None
        email = next((e for (t, e), f in self.fichas.items() if t == tenant and f == ficha), None)
        extra = self.datos[ficha]
        return {
            "nombre": extra.get("nombre"),
            "telefono": extra.get("telefono"),
            "email": email,
            "politica_version": extra.get("politica_version"),
            "politica_aceptada_at": extra.get("politica_aceptada_at"),
        }

    def _email_propio(self, tenant, ficha):
        if not self._contexto_es(tenant) or ficha not in self.datos or self.datos[ficha].get("borrada"):
            return None
        return {"email": next((e for (t, e), f in self.fichas.items() if t == tenant and f == ficha), None)}

    def _vincular_codigos(self, tenant, email_hash, ficha):
        ligados = [
            c
            for c in self.codigos
            if self._visible(c, tenant) and c["email_hash"] == email_hash and c["end_customer_id"] is None
        ]
        for c in ligados:
            c["end_customer_id"] = ficha
        return len(ligados)

    def _anonimizar(self, ficha):
        """`anonymize_end_customer`: lo que hace la función de la base con el rol de la web (probada en integración)."""
        tenant = self.tenant_del_contexto
        propia = next(((t, e) for (t, e), f in self.fichas.items() if f == ficha and str(t) == tenant), None)
        if tenant is None or propia is None:
            raise PermissionError("tenant mismatch: end_customer inexistente o de otro tenant")
        del self.fichas[propia]
        self.datos[ficha] = {"borrada": True}
        self.canales = {k: c for k, c in self.canales.items() if c["ficha"] != ficha}
        self.sesiones = [s for s in self.sesiones if s["end_customer_id"] != ficha]
        self.codigos = [c for c in self.codigos if c["end_customer_id"] != ficha]
        self.anonimizados.append(ficha)
        self._auditar("anonymize_end_customer", "end_customers", ficha, json.dumps({"bookings_cancelled": 0}), None)
        self.auditoria[-1]["actor_tipo"] = "web"

    def _revocar(self, sesion_id, tenant):
        for s in self.sesiones:
            if s["id"] == sesion_id and self._visible(s, tenant) and not s["revocada"]:
                s["revocada"] = True
                return {"id": sesion_id}
        return None

    def _auditar(self, accion, entidad, entidad_id, metadata, tenant):
        # `write_audit_log`: el actor (`web`) lo da el rol; el negocio y quién actúa, el contexto de la transacción.
        if self.tenant_del_contexto is None or (tenant is not None and str(tenant) != self.tenant_del_contexto):
            raise PermissionError("audit_log exige el contexto del negocio")
        self.auditoria.append(
            {
                "accion": accion,
                "entidad": entidad,
                "entidad_id": entidad_id,
                "metadata": None if metadata is None else json.loads(metadata),
                "tenant": self.tenant_del_contexto,
                "actor": self.actor_del_contexto,
            }
        )
        return uuid.uuid4()


class _NoManejada:
    def __repr__(self) -> str:
        return "NO_MANEJADA"


NO_MANEJADA = _NoManejada()


class TurnstileFalso:
    """Verificador de captcha de prueba: acepta, rechaza o no responde, y deja constancia de cada consulta."""

    def __init__(self, bitacora: list[str]) -> None:
        self.bitacora = bitacora
        self.valido = True
        self.error: BaseException | None = None
        self.demora: float | None = None  # segundos que tarda en contestar (para probar el plazo)
        self.consultas: list[tuple[str | None, str | None]] = []
        self.acciones: list[str | None] = []
        self.cerrado = False

    async def verificar(self, token: str | None, ip: str | None = None, action: str | None = None) -> bool:
        self.bitacora.append("turnstile")
        self.acciones.append(action)
        self.consultas.append((token, ip))
        if self.demora is not None:
            import asyncio

            await asyncio.sleep(self.demora)
        if self.error is not None:
            raise self.error
        return self.valido

    async def cerrar(self) -> None:
        self.cerrado = True


class EmailFalso:
    """Cliente de email de prueba: guarda lo enviado (destino y texto) o falla."""

    def __init__(self, bitacora: list[str]) -> None:
        self.bitacora = bitacora
        self.error: BaseException | None = None
        self.durante_envio = None  # corrutina que corre mientras el envío está en curso, con el texto del email
        self.enviados: list[dict] = []
        self.cerrado = False

    async def enviar(
        self,
        destino: str,
        asunto: str,
        texto: str,
        html: str | None = None,
        *,
        cabeceras: dict[str, str] | None = None,
    ) -> None:
        self.bitacora.append("email")
        if self.durante_envio is not None:
            await self.durante_envio(texto)
        if self.error is not None:
            raise self.error
        self.enviados.append(
            {"destino": destino, "asunto": asunto, "texto": texto, "html": html, "cabeceras": cabeceras}
        )

    async def cerrar(self) -> None:
        self.cerrado = True

    def ultimo_codigo(self) -> str:
        """El código de 6 dígitos del último email enviado."""
        import re

        return re.search(r"\b(\d{6})\b", self.enviados[-1]["texto"]).group(1)  # type: ignore[union-attr]
