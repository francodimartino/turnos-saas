"""Las alertas de comportamiento de ataque: dispara al superar el umbral y no por debajo, sin datos personales, con
memoria acotada, sin 500 ante datos raros y sin mezclar negocios (el detector no toca la base: todo está en memoria)."""

import json
import secrets
import uuid

import pytest
import sentry_sdk

from turnos_observabilidad import ActorEvento, TipoIdentidad, configurar_clave_eventos, emitir_evento_seguridad
from turnos_observabilidad import alertas_seguridad as al
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales, sin_datos_personales_en

EMAIL = "ana.perez@ejemplo.com"
IP = "203.0.113.77"
NEGOCIO_A = str(uuid.uuid4())
NEGOCIO_B = str(uuid.uuid4())
USUARIO_MFA = str(uuid.uuid4())


class Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture
def alertas(reloj):
    """Un detector propio instalado como el del proceso; las alertas quedan en la lista."""
    recibidas: list[dict] = []
    anterior = al.configurar_detector(
        al.DetectorDeAlertas(notificador=recibidas.append, reloj=reloj, alertar_ingresos_plataforma=True)
    )
    configurar_clave_eventos(secrets.token_urlsafe(32))
    yield recibidas
    al.configurar_detector(anterior)


def _email(valor):
    return ActorEvento(TipoIdentidad.EMAIL, valor)


def _emitir(tipo, **datos):
    datos.setdefault("resultado", "ok")
    datos.setdefault("recurso", "sesion")
    assert emitir_evento_seguridad(tipo, **datos)


def _denegado(actor=EMAIL, ip=None, tenant=NEGOCIO_A):
    _emitir("acceso_denegado", resultado="denegado", actor=_email(actor), ip=ip, tenant_id=tenant, motivo="sin_permiso")


def _cliente(actor=EMAIL, tenant=NEGOCIO_A, cliente=None):
    _emitir(
        "lectura_cliente", recurso="cliente", recurso_id=cliente or uuid.uuid4(), actor=_email(actor), tenant_id=tenant
    )


def _pedido(tenant=NEGOCIO_A, email=EMAIL):
    _emitir("pedido_codigo", recurso="codigo", actor=_email(email), tenant_id=tenant, ip=IP)


def _turnstile(tenant=NEGOCIO_A):
    _emitir(
        "login_fallido", resultado="fallido", actor=_email(EMAIL), tenant_id=tenant, ip=IP, motivo="turnstile_invalido"
    )


def _owner(motivo="owner_otorgado", tenant=NEGOCIO_A):
    _emitir(
        "cambio_permisos",
        recurso="staff",
        recurso_id=uuid.uuid4(),
        actor=_email(EMAIL),
        tenant_id=tenant,
        motivo=motivo,
    )


def _login_admin(actor=EMAIL):
    _emitir("login_ok", actor=_email(actor), ip=IP)


def _fallo_de_login():
    _emitir("login_fallido", resultado="fallido", actor=_email(EMAIL), ip=IP, motivo="credenciales_invalidas")


def _fallo_de_mfa():
    _emitir(
        "mfa_fallido",
        resultado="fallido",
        recurso="mfa",
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO_MFA),
        ip=IP,
        motivo="codigo_mfa_invalido",
    )


# (nombre, emisor de un hecho, umbral)
CASOS = [
    (al.ACCESOS_DENEGADOS, _denegado, al.UMBRAL_ACCESOS_DENEGADOS),
    (al.LECTURA_MASIVA_DE_CLIENTES, _cliente, al.UMBRAL_CLIENTES_DISTINTOS),
    (al.PICO_PEDIDOS_CODIGO, _pedido, al.UMBRAL_PEDIDOS_CODIGO),
    (al.PICO_RECHAZOS_TURNSTILE, _turnstile, al.UMBRAL_RECHAZOS_TURNSTILE),
    (al.CAMBIO_PERMISOS_DUENO, _owner, al.UMBRAL_CAMBIOS_DUENO),
    (al.INGRESO_PLATAFORMA, _login_admin, al.UMBRAL_INGRESOS_PLATAFORMA),
    (al.RAFAGA_FALLOS_LOGIN, _fallo_de_login, al.UMBRAL_FALLOS_LOGIN),
    (al.RAFAGA_FALLOS_MFA, _fallo_de_mfa, al.UMBRAL_FALLOS_MFA),
]
IDS = [c[0] for c in CASOS]


@pytest.mark.parametrize(("nombre", "emisor", "umbral"), CASOS, ids=IDS)
def test_dispara_al_llegar_al_umbral_y_no_por_debajo(alertas, nombre, emisor, umbral):
    for _ in range(umbral - 1):
        emisor()
    assert alertas == []
    emisor()
    assert [a["alerta"] for a in alertas] == [nombre]
    assert alertas[0]["umbral"] == umbral
    assert alertas[0]["ventana_seg"] == al.VENTANA_SEG


@pytest.mark.parametrize(("nombre", "emisor", "umbral"), CASOS, ids=IDS)
def test_tras_la_alerta_pide_otro_umbral_completo(alertas, nombre, emisor, umbral):
    for _ in range(umbral * 2 - 1):
        emisor()
    assert len(alertas) == 1
    emisor()
    assert len(alertas) == 2


@pytest.mark.parametrize(("nombre", "emisor", "umbral"), CASOS, ids=IDS)
def test_los_hechos_vencidos_no_suman(alertas, reloj, nombre, emisor, umbral):
    if umbral == 1:
        pytest.skip("con umbral 1 cada hecho alerta por sí solo")
    for _ in range(umbral - 1):
        emisor()
    reloj.ahora += al.VENTANA_SEG + 1
    emisor()
    assert alertas == []


@pytest.mark.parametrize(("nombre", "emisor", "umbral"), CASOS, ids=IDS)
def test_las_alertas_no_llevan_datos_personales(alertas, nombre, emisor, umbral):
    for _ in range(umbral):
        emisor()
    [alerta] = alertas
    sin_datos_personales_en(json.dumps(alerta), EMAIL, "ana.perez", IP)


def test_cien_pedidos_de_codigo_disparan_la_alerta(alertas):
    with capturar_eventos() as capturados:
        for i in range(100):
            _pedido(email=f"persona{i}@ejemplo.com")
    assert [a["alerta"] for a in alertas] == [al.PICO_PEDIDOS_CODIGO]
    assert alertas[0]["tenant_id"] == NEGOCIO_A
    assert len(capturados.de("pedido_codigo")) == 100
    for evento in capturados.todos():
        sin_datos_personales(evento, "persona1@", IP)


def test_los_umbrales_son_generosos():
    assert al.UMBRAL_ACCESOS_DENEGADOS >= 20
    assert al.UMBRAL_CLIENTES_DISTINTOS >= 50
    assert al.UMBRAL_PEDIDOS_CODIGO >= 30
    assert al.UMBRAL_RECHAZOS_TURNSTILE >= 20
    assert al.VENTANA_SEG == 600


def test_la_misma_ficha_leida_muchas_veces_no_es_lectura_masiva(alertas):
    ficha = uuid.uuid4()
    for _ in range(al.UMBRAL_CLIENTES_DISTINTOS * 2):
        _cliente(cliente=ficha)
    assert alertas == []


def test_los_accesos_denegados_se_cuentan_por_ip_aunque_cambie_el_actor(alertas):
    for i in range(al.UMBRAL_ACCESOS_DENEGADOS):
        _denegado(actor=f"actor{i}@ejemplo.com", ip=IP)
    assert [a["alerta"] for a in alertas] == [al.ACCESOS_DENEGADOS]
    assert "huella_ip" in alertas[0]
    assert "actor_id" not in alertas[0]


def test_un_login_con_negocio_no_es_login_de_admin(alertas):
    for _ in range(5):
        _emitir("login_ok", actor=_email(EMAIL), tenant_id=NEGOCIO_A)
    assert alertas == []


def test_solo_el_owner_alerta_en_cambios_de_permisos(alertas):
    _owner("permisos_cambiados")
    _owner("staff_reactivado")
    assert alertas == []
    _owner("owner_revocado")
    assert len(alertas) == 1


# --- aislamiento entre negocios (el detector no persiste: se prueba que las claves son por negocio) ---


@pytest.mark.parametrize(("nombre", "emisor", "umbral"), CASOS[:4], ids=IDS[:4])
def test_un_pico_en_un_negocio_no_suma_al_otro(alertas, nombre, emisor, umbral):
    for _ in range(umbral - 1):
        emisor(tenant=NEGOCIO_A)
    for _ in range(umbral - 1):
        emisor(tenant=NEGOCIO_B)
    assert alertas == []


@pytest.mark.parametrize(("nombre", "emisor", "umbral"), CASOS[:4], ids=IDS[:4])
def test_el_pico_de_un_negocio_no_oculta_la_alerta_del_otro(alertas, nombre, emisor, umbral):
    for _ in range(umbral * 3):
        emisor(tenant=NEGOCIO_A)
    antes = len(alertas)
    assert antes == 3
    for _ in range(umbral):
        emisor(tenant=NEGOCIO_B)
    nuevas = alertas[antes:]
    assert [(a["alerta"], a["tenant_id"]) for a in nuevas] == [(nombre, NEGOCIO_B)]
    assert {a["tenant_id"] for a in alertas[:antes]} == {NEGOCIO_A}


def test_el_mismo_actor_en_dos_negocios_no_junta_sus_conteos(alertas):
    for _ in range(al.UMBRAL_ACCESOS_DENEGADOS - 1):
        _denegado(tenant=NEGOCIO_A)
        _denegado(tenant=NEGOCIO_B)
    assert alertas == []
    _denegado(tenant=NEGOCIO_B)
    assert [a["tenant_id"] for a in alertas] == [NEGOCIO_B]


# --- memoria acotada ---


def test_las_claves_vencidas_se_descartan_al_llegar_al_tope(reloj):
    detector = al.DetectorDeAlertas(notificador=lambda a: None, reloj=reloj, max_claves=10)
    for _ in range(10):
        detector.observar({"evento": "pedido_codigo", "tenant_id": str(uuid.uuid4())})
    assert detector.claves_vivas() == 10
    reloj.ahora += al.VENTANA_SEG + 1
    detector.observar({"evento": "pedido_codigo", "tenant_id": NEGOCIO_A})
    assert detector.claves_vivas() == 1


def test_el_numero_de_claves_tiene_tope(reloj):
    detector = al.DetectorDeAlertas(notificador=lambda a: None, reloj=reloj, max_claves=25)
    for _ in range(500):
        detector.observar({"evento": "acceso_denegado", "tenant_id": str(uuid.uuid4()), "actor_id": "x"})
        reloj.ahora += 0.001
    assert detector.claves_vivas() <= 25


def test_cada_ventana_guarda_a_lo_sumo_el_umbral(reloj):
    ventanas = al._Ventanas(umbral=5, maximo=10)
    for i in range(1000):
        ventanas.agregar("k", 1000.0 + i * 0.0001)
    assert len(ventanas._claves["k"]) <= 5


def test_las_lecturas_distintas_guardadas_estan_acotadas(reloj):
    detector = al.DetectorDeAlertas(notificador=lambda a: None, reloj=reloj)
    for _ in range(al.UMBRAL_CLIENTES_DISTINTOS - 1):
        detector.observar({"evento": "lectura_cliente", "actor_id": "a", "recurso": f"cliente:{uuid.uuid4()}"})
    [(_, ventanas)] = [v for k, v in detector._por_regla.items() if k == al.LECTURA_MASIVA_DE_CLIENTES]
    assert len(ventanas._claves[(None, "a")]) < al.UMBRAL_CLIENTES_DISTINTOS


# --- casos límite: nunca levanta ---


@pytest.mark.parametrize(
    "evento",
    [
        {},
        {"evento": None},
        {"evento": 5, "tenant_id": []},
        {"evento": "acceso_denegado"},
        {"evento": "acceso_denegado", "actor_id": {"a": 1}, "tenant_id": object()},
        {"evento": "lectura_cliente", "actor_id": "a"},
        {"evento": "cambio_permisos", "motivo": ["owner_otorgado"]},
        {"evento": "login_ok"},
    ],
)
def test_datos_raros_no_levantan(reloj, evento):
    detector = al.DetectorDeAlertas(notificador=lambda a: None, reloj=reloj)
    assert isinstance(detector.observar(evento), list)


def test_un_notificador_roto_no_rompe_a_quien_emite(reloj):
    def roto(alerta):
        raise RuntimeError("sentry caído")

    anterior = al.configurar_detector(al.DetectorDeAlertas(notificador=roto, reloj=reloj))
    try:
        _owner()
        _login_admin()
    finally:
        al.configurar_detector(anterior)


def test_un_fallo_interno_del_detector_no_rompe_el_pedido(monkeypatch):
    def falla(evento):
        raise RuntimeError("bug")

    detector = al.DetectorDeAlertas(notificador=lambda a: None)
    monkeypatch.setattr(detector, "_evaluar", falla)
    anterior = al.configurar_detector(detector)
    try:
        assert emitir_evento_seguridad("login_ok", resultado="ok", recurso="sesion", actor=_email(EMAIL))
    finally:
        al.configurar_detector(anterior)


def test_un_evento_invalido_no_llega_al_detector(alertas):
    assert not emitir_evento_seguridad("no_existe", resultado="ok", recurso="sesion")
    assert alertas == []


def test_el_destino_por_defecto_es_un_mensaje_de_sentry(monkeypatch):
    mensajes = []
    monkeypatch.setattr(
        sentry_sdk, "capture_message", lambda mensaje, level=None, **_: mensajes.append((mensaje, level))
    )
    al.notificar_a_sentry({"alerta": al.INGRESO_PLATAFORMA, "tenant_id": None, "cantidad": 1, "umbral": 1})
    assert mensajes == [("alerta_seguridad:login_admin", "warning")]


# --- umbrales por parámetro ---


def test_el_detector_recibe_los_umbrales_por_parametro(reloj):
    recibidas: list[dict] = []
    detector = al.DetectorDeAlertas(notificador=recibidas.append, reloj=reloj, umbrales=al.Umbrales(pedidos_codigo=3))
    evento = {"evento": "pedido_codigo", "tenant_id": NEGOCIO_A}
    detector.observar(evento)
    detector.observar(evento)
    assert recibidas == []
    detector.observar(evento)
    assert [(a["alerta"], a["umbral"]) for a in recibidas] == [(al.PICO_PEDIDOS_CODIGO, 3)]


def test_sin_parametros_valen_las_constantes():
    u = al.Umbrales()
    assert (u.accesos_denegados, u.clientes_distintos, u.pedidos_codigo) == (
        al.UMBRAL_ACCESOS_DENEGADOS,
        al.UMBRAL_CLIENTES_DISTINTOS,
        al.UMBRAL_PEDIDOS_CODIGO,
    )


@pytest.mark.parametrize("valor", [0, -1, True, 1.5, "3", None])
def test_un_umbral_invalido_se_rechaza(valor):
    with pytest.raises(ValueError, match="umbral_invalido"):
        al.Umbrales(accesos_denegados=valor)


# --- concurrencia ---


@pytest.mark.parametrize("hilos", [8])
def test_varios_hilos_dan_exactamente_una_alerta_por_umbral_y_ninguna_excepcion(reloj, hilos):
    import threading

    recibidas: list[dict] = []
    detector = al.DetectorDeAlertas(notificador=recibidas.append, reloj=reloj)
    por_hilo = al.UMBRAL_PEDIDOS_CODIGO * 2 // hilos + 1  # en total más de 2 umbrales, menos de 3
    errores: list[BaseException] = []
    salida = threading.Barrier(hilos)

    def trabajar():
        try:
            salida.wait()
            for _ in range(por_hilo):
                detector.observar({"evento": "pedido_codigo", "tenant_id": NEGOCIO_A})
        except BaseException as error:  # noqa: BLE001
            errores.append(error)

    ts = [threading.Thread(target=trabajar) for _ in range(hilos)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert errores == []
    total = por_hilo * hilos
    assert len(recibidas) == total // al.UMBRAL_PEDIDOS_CODIGO == 2


def test_hilos_de_dos_negocios_a_la_vez_no_se_mezclan(reloj):
    import threading

    recibidas: list[dict] = []
    detector = al.DetectorDeAlertas(notificador=recibidas.append, reloj=reloj)

    def trabajar(tenant):
        for _ in range(al.UMBRAL_PEDIDOS_CODIGO):
            detector.observar({"evento": "pedido_codigo", "tenant_id": tenant})

    ts = [threading.Thread(target=trabajar, args=(t,)) for t in (NEGOCIO_A, NEGOCIO_B)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(a["tenant_id"] for a in recibidas) == sorted([NEGOCIO_A, NEGOCIO_B])


# --- vacíos y duplicados, por regla ---

_VACIOS = [
    ({"evento": "acceso_denegado"}, "sin actor ni IP"),
    ({"evento": "acceso_denegado", "actor_id": "", "huella_ip": ""}, "actor e IP vacíos"),
    ({"evento": "acceso_denegado", "actor_id": None, "huella_ip": None, "tenant_id": NEGOCIO_A}, "actor e IP nulos"),
    ({"evento": "lectura_cliente", "tenant_id": NEGOCIO_A, "recurso": "cliente:x"}, "lectura sin actor"),
    ({"evento": "lectura_cliente", "tenant_id": NEGOCIO_A, "actor_id": "a"}, "lectura sin recurso"),
    ({"evento": "lectura_cliente", "tenant_id": NEGOCIO_A, "actor_id": "a", "recurso": ""}, "recurso vacío"),
    ({"evento": "cambio_permisos", "tenant_id": NEGOCIO_A}, "cambio sin motivo"),
    ({"evento": "cambio_permisos", "tenant_id": NEGOCIO_A, "motivo": ""}, "motivo vacío"),
    ({"evento": "login_fallido", "tenant_id": NEGOCIO_A}, "login fallido sin motivo"),
    ({"evento": "login_ok"}, "login sin nada"),
]


@pytest.mark.parametrize(("evento", "descripcion"), _VACIOS, ids=[d for _, d in _VACIOS])
def test_un_evento_con_datos_ausentes_no_alerta_ni_levanta(reloj, evento, descripcion):
    detector = al.DetectorDeAlertas(
        notificador=lambda a: None, reloj=reloj, umbrales=al.Umbrales(accesos_denegados=1, clientes_distintos=1)
    )
    for _ in range(5):
        assert detector.observar(evento) == []
    assert detector.claves_vivas() == 0


@pytest.mark.parametrize(("nombre", "emisor", "umbral"), CASOS[:4], ids=IDS[:4])
def test_un_negocio_ausente_se_cuenta_aparte_y_no_se_mezcla_con_los_demas(alertas, nombre, emisor, umbral):
    for _ in range(umbral - 1):
        emisor(tenant=None)
        emisor(tenant=NEGOCIO_A)
    assert alertas == []
    emisor(tenant=None)
    assert [(a["alerta"], a["tenant_id"]) for a in alertas] == [(nombre, None)]


def test_el_mismo_evento_repetido_cuenta_cada_vez_salvo_la_misma_ficha(alertas):
    # Duplicados: un pedido repetido es un pedido más; una misma ficha leída varias veces es una sola lectura.
    for _ in range(al.UMBRAL_PEDIDOS_CODIGO):
        _pedido(email=EMAIL)
    assert len(alertas) == 1
    ficha = uuid.uuid4()
    for _ in range(al.UMBRAL_CLIENTES_DISTINTOS * 2):
        _cliente(cliente=ficha)
    assert len(alertas) == 1


# --- quién puede producir el ingreso de la plataforma ---


def test_por_defecto_un_login_sin_negocio_no_alerta(reloj):
    recibidas: list[dict] = []
    detector = al.DetectorDeAlertas(notificador=recibidas.append, reloj=reloj)
    for _ in range(5):
        detector.observar({"evento": "login_ok", "actor_id": "a", "tenant_id": None})
    assert recibidas == []
    assert detector.alertar_ingresos_plataforma is False


def test_solo_el_admin_backend_activa_la_alerta_de_ingresos():
    from pathlib import Path

    apps = Path(__file__).resolve().parents[3]
    quienes = sorted(
        str(p.relative_to(apps).parts[0])
        for p in apps.rglob("*.py")
        if "tests" not in p.relative_to(apps).parts
        and p.name != "alertas_seguridad.py"
        and "alertar_ingresos_plataforma=True" in p.read_text(encoding="utf-8")
    )
    assert quienes == ["admin-backend"]


def test_las_rafagas_de_fallos_cuentan_por_cuenta_y_no_se_mezclan(alertas):
    for _ in range(al.UMBRAL_FALLOS_LOGIN - 1):
        _fallo_de_login()
    for _ in range(al.UMBRAL_FALLOS_LOGIN - 1):
        _emitir("login_fallido", resultado="fallido", actor=_email("otra@ejemplo.com"), motivo="credenciales_invalidas")
    assert alertas == []


def test_un_fallo_de_login_sin_actor_no_suma_a_ninguna_cuenta(alertas):
    for _ in range(al.UMBRAL_FALLOS_LOGIN * 2):
        _emitir("login_fallido", resultado="fallido", ip=IP, motivo="limite_ip")
    assert alertas == []
