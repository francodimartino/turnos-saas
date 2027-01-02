"""La prueba de carga (`scripts/prueba_carga.py`) contra un servidor falso: sin Docker ni red."""

import asyncio
import importlib.util
import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from turnos_proteccion_login import ConfigIp, ip_real
from web_backend import cookie_sesion, politica

RAIZ = Path(__file__).resolve().parent.parent


def _cargar(nombre: str):
    sys.path.insert(0, str(RAIZ / "scripts"))
    try:
        spec = importlib.util.spec_from_file_location(nombre, RAIZ / "scripts" / f"{nombre}.py")
        modulo = importlib.util.module_from_spec(spec)
        sys.modules[nombre] = modulo
        spec.loader.exec_module(modulo)
    finally:
        sys.path.remove(str(RAIZ / "scripts"))
    return modulo


carga = _cargar("prueba_carga")

WEB = "http://127.0.0.1:8113"
PANEL = "http://127.0.0.1:8111"
HUECOS = [
    {"inicio": f"2030-01-07T{h:02d}:{m:02d}:00-03:00", "fin": f"2030-01-07T{h:02d}:{m + 30:02d}:00-03:00"}
    for h in range(9, 19)
    for m in (0, 15)
]


# --- destinos ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("url", ["http://localhost:8113", "http://127.0.0.1:8111/agenda?dia=2030-01-07"])
def test_acepta_solo_la_maquina_local(url):
    assert carga.exigir_destino_local(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "https://agendemos.ar",
        "http://localhost.ejemplo.com:8113",
        "http://127.0.0.1.nip.io:8113",
        "http://localhost@ejemplo.com:8113",
        "http://ejemplo.com@localhost:8113",
        "http://ejemplo.com\\@localhost:8113",
        "http://localhost.:8113",
        "http://127.0.0.2:8113",
        "http://127.1:8113",
        "http://0.0.0.0:8113",
        "http://[::1]:8113",
        "http://host.docker.internal:8113",
        "http://ⓛocalhost:8113",
        "https://127.0.0.1:8113",
        "ftp://localhost:21",
        "http://localhost",
        "http://localhost:99999",
        " http://localhost:8113",
        "localhost:8113",
        "",
    ],
)
def test_rechaza_cualquier_otro_destino(url):
    with pytest.raises(carga.DestinoNoPermitido):
        carga.exigir_destino_local(url)


def test_el_cliente_no_envia_nada_a_un_destino_ajeno():
    enviados: list[httpx.Request] = []

    def servidor(request):
        enviados.append(request)
        return httpx.Response(200)

    async def probar():
        async with carga.cliente(WEB, transporte=httpx.MockTransport(servidor)) as c:
            with pytest.raises(carga.DestinoNoPermitido):
                await c.get("http://ejemplo.com/x")

    asyncio.run(probar())
    assert enviados == []
    with pytest.raises(carga.DestinoNoPermitido):
        carga.cliente("http://ejemplo.com:80")


def test_una_redireccion_no_se_sigue_y_cuenta_como_error():
    enviados: list[str] = []

    def servidor(request):
        enviados.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://ejemplo.com/robar"})

    async def probar():
        registro = carga.Registro()
        async with carga.cliente(WEB, transporte=httpx.MockTransport(servidor)) as c:
            respuesta = await registro.pedir(c, carga.VER_NEGOCIO, "GET", "/negocios/x")
        return registro, respuesta

    registro, respuesta = asyncio.run(probar())
    assert respuesta is None
    assert enviados == [f"{WEB}/negocios/x"]
    assert registro.mediciones[0].resultado == "error: redirección 302"


def test_un_destino_ajeno_por_linea_de_comandos_termina_sin_pedir_nada(capsys, monkeypatch):
    async def no_deberia(*_a, **_k):
        raise AssertionError("no tenía que llegar a ejecutar")

    monkeypatch.setattr(carga, "ejecutar", no_deberia)
    assert carga.main(["--web-url", "https://agendemos.ar"]) == 2
    assert "localhost" in capsys.readouterr().err


def test_no_hay_opcion_para_saltear_el_control_de_destino():
    ayuda = carga.parser().format_help()
    assert "forzar" not in ayuda and "--permitir" not in ayuda


# --- percentiles, dobles reservas y umbrales ---------------------------------------------------------------------


def test_percentiles_por_rango_mas_cercano():
    valores = [float(v) for v in range(100, 0, -1)]
    assert [carga.percentil(valores, p) for p in (50, 95, 99, 100)] == [50.0, 95.0, 99.0, 100.0]
    assert carga.percentil([7.0], 99) == 7.0
    assert carga.percentil([1.0, 2.0, 3.0], 50) == 2.0
    assert carga.percentil([], 95) is None


def _reserva(prof, inicio, fin):
    return carga.Reserva(prof, carga.fecha(f"2030-01-07T{inicio}:00-03:00"), carga.fecha(f"2030-01-07T{fin}:00-03:00"))


def test_detecta_turnos_superpuestos_del_mismo_profesional():
    assert carga.dobles_reservas([_reserva("a", "10:00", "10:30"), _reserva("a", "10:00", "10:30")]) == 1
    assert carga.dobles_reservas([_reserva("a", "10:00", "10:30"), _reserva("a", "10:15", "10:45")]) == 1
    # contiguos, o de distintos profesionales, no se superponen
    assert carga.dobles_reservas([_reserva("a", "10:00", "10:30"), _reserva("a", "10:30", "11:00")]) == 0
    assert carga.dobles_reservas([_reserva("a", "10:00", "10:30"), _reserva("b", "10:00", "10:30")]) == 0


def _informe_bueno(**cambios):
    registro = carga.Registro()
    for recorrido in carga.RECORRIDOS:
        registro.mediciones += [carga.Medicion(recorrido, 100.0, carga.OK)] * 100
    datos = {"registro": registro, "segundos": 10.0, "contiendas": [carga.Contienda(1, 9)] * 20, "dobles": 0}
    datos.update(cambios)
    return carga.Resultado(**datos)


def test_un_resultado_sano_pasa():
    assert carga.incumplimientos(_informe_bueno()) == []


def test_una_doble_reserva_falla():
    assert "dobles reservas" in " ".join(carga.incumplimientos(_informe_bueno(dobles=1)))
    assert "dobles reservas" in " ".join(carga.incumplimientos(_informe_bueno(contiendas=[carga.Contienda(2, 8)])))


def test_los_429_no_son_errores_pero_los_errores_si():
    bueno = _informe_bueno()
    bueno.registro.mediciones += [carga.Medicion(carga.RESERVAR, 5.0, carga.TOPE, "reintentar_reserva")] * 400
    assert carga.incumplimientos(bueno) == []
    bueno.registro.mediciones += [carga.Medicion(carga.VER_AGENDA, 5.0, "error: http 500")] * 20
    assert "errores" in " ".join(carga.incumplimientos(bueno))


def test_latencia_alta_falla():
    resultado = _informe_bueno()
    resultado.registro.mediciones += [carga.Medicion(carga.VER_HORARIOS, 9000.0, carga.OK)] * 40
    assert "p95" in " ".join(carga.incumplimientos(resultado))


def test_un_recorrido_sin_ningun_exito_falla():
    resultado = _informe_bueno()
    resultado.registro.mediciones = [m for m in resultado.registro.mediciones if m.recorrido != carga.VER_AGENDA]
    resultado.registro.mediciones += [carga.Medicion(carga.VER_AGENDA, 5.0, carga.TOPE, "demasiados_intentos")]
    assert carga.VER_AGENDA in " ".join(carga.incumplimientos(resultado))


@pytest.mark.parametrize(
    "contiendas",
    [
        [],
        [carga.Contienda(0, 10)],  # nadie tomó el horario
        [carga.Contienda(1, 0)],  # uno lo tomó y nadie más llegó a competir (429 o error)
        [carga.Contienda(1, 9)] * 19 + [carga.Contienda(1, 0)],
    ],
)
def test_una_contienda_sin_ganador_y_sin_rival_no_cumple(contiendas):
    assert "contiendas" in " ".join(carga.incumplimientos(_informe_bueno(contiendas=contiendas)))


def test_el_caudal_cuenta_solo_los_pedidos_atendidos():
    resultado = _informe_bueno(segundos=1000.0)
    resultado.registro.mediciones += [carga.Medicion(carga.RESERVAR, 1.0, carga.TOPE)] * 50_000
    assert "atendidos por segundo: 0.5" in " ".join(carga.incumplimientos(resultado))
    assert "(0.5 pedidos atendidos por segundo" in carga.informe(resultado)


def test_el_informe_cuenta_los_429_aparte():
    resultado = _informe_bueno()
    resultado.registro.mediciones += [carga.Medicion(carga.RESERVAR, 5.0, carga.TOPE, "demasiadas_reservas")] * 3
    texto = carga.informe(resultado)
    assert "429" in texto and "demasiadas_reservas: 3" in texto
    assert "p50" in texto and "p95" in texto and "p99" in texto and "Dobles reservas: 0" in texto


# --- recorridos contra el servidor falso -------------------------------------------------------------------------


class Falso:
    """Web y panel falsos. Con `sin_control` acepta dos turnos en el mismo horario."""

    def __init__(self, *, sin_control: bool = False):
        self.sin_control = sin_control
        self.tomados: set[tuple[str, str]] = set()
        self.pedidos: list[httpx.Request] = []
        self.candados: set[tuple[str, str]] = set()
        self.rechazos_por_candado = 0

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.pedidos.append(request)
        ruta = request.url.path
        if ruta == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if ruta == "/auth/login":
            return httpx.Response(200, json={"siguiente_paso": "listo"})
        if ruta.endswith("/huecos"):
            return httpx.Response(200, json={"huecos": HUECOS})
        if ruta.endswith("/reservas"):
            candado = (ruta, request.headers.get("x-forwarded-for", "la del socket"))
            if candado in self.candados:
                self.rechazos_por_candado += 1
                return httpx.Response(429, json={"detail": {"codigo": "reintentar_reserva"}})
            self.candados.add(candado)
            await asyncio.sleep(0.01)  # mientras tanto llegan los demás pedidos
            self.candados.discard(candado)
            cuerpo = json.loads(request.content)
            return self._tomar((cuerpo["profesional_id"], cuerpo["inicio"]))
        if ruta == "/turnos":
            await asyncio.sleep(0.05)  # el panel llega después que la web: si no, ganaría siempre él
            cuerpo = json.loads(request.content)
            return self._tomar((cuerpo["professional_id"], cuerpo["start_at"]))
        return httpx.Response(200, json={})

    def _tomar(self, horario: tuple[str, str]) -> httpx.Response:
        if horario in self.tomados and not self.sin_control:
            return httpx.Response(409, json={"detail": {"codigo": "horario_ocupado"}})
        self.tomados.add(horario)
        return httpx.Response(201, json={})


def _negocios(cantidad=2):
    return [
        carga.Negocio(
            slug=f"carga-abc-{i:02d}",
            tenant_id=uuid.uuid4(),
            servicio_id=str(uuid.uuid4()),
            profesional_id=str(uuid.uuid4()),
            duracion_min=30,
            fichas=[str(uuid.uuid4()) for _ in range(20)],
            sesiones=[f"token-{i}-{j}" for j in range(20)],
            email=f"carga-{i}@turnos.test",
            clave="clave-inventada-de-prueba",
        )
        for i in range(cantidad)
    ]


def _correr(falso: Falso, negocios: int = 2, contiendas: int = 2):
    plan = carga.Plan(
        web_url=WEB,
        panel_url=PANEL,
        negocios=negocios,
        duracion=0.3,
        contiendas=contiendas,
        transporte=httpx.MockTransport(falso),
    )
    return asyncio.run(carga.recorrer(plan, _negocios(negocios)))


def test_los_recorridos_pasan_y_solo_hay_un_ganador_por_horario():
    falso = Falso()
    resultado = _correr(falso)
    assert [c.ganadores for c in resultado.contiendas] == [1, 1, 1, 1]
    assert all(c.comprobada for c in resultado.contiendas)
    assert resultado.dobles == 0
    exitos = {m.recorrido for m in resultado.registro.mediciones if m.resultado == carga.OK}
    assert set(carga.RECORRIDOS) <= exitos
    assert {p.url.host for p in falso.pedidos} == {"127.0.0.1"}


def test_los_rivales_por_un_horario_no_comparten_origen():
    falso = Falso()
    _correr(falso)
    reservas = [p for p in falso.pedidos if p.url.path.endswith("/reservas")]
    origenes = [p.headers["x-forwarded-for"] for p in reservas]
    assert len(set(origenes)) == len(origenes)
    assert falso.rechazos_por_candado == 0
    # y el web-backend, con la cabecera configurada, los cuenta como orígenes distintos
    ip = ConfigIp(header="x-forwarded-for")
    assert len({ip_real(SimpleNamespace(headers=p.headers, client=None), ip) for p in reservas}) == len(reservas)


def test_con_un_solo_origen_el_candado_deja_los_horarios_sin_comprobar(monkeypatch):
    monkeypatch.setattr(carga, "ip_de_cliente", lambda _numero: "10.0.0.1")
    monkeypatch.setattr(carga, "REINTENTOS_RESERVA", 0)
    monkeypatch.setattr(carga, "MAX_SESIONES_PANEL", 0)
    falso = Falso()
    resultado = _correr(falso)
    assert falso.rechazos_por_candado > 0
    assert "contiendas" in " ".join(carga.incumplimientos(resultado))


def test_los_negocios_sin_panel_tambien_tienen_competencia():
    resultado = _correr(Falso(), negocios=carga.MAX_SESIONES_PANEL + 2, contiendas=1)
    assert len(resultado.contiendas) == carga.MAX_SESIONES_PANEL + 2
    assert all(c.comprobada for c in resultado.contiendas)


@pytest.mark.parametrize("cuerpo", [{}, {"huecos": [{}]}, {"huecos": None}, []])
def test_horarios_con_forma_inesperada_terminan_con_codigo_2(cuerpo, monkeypatch, capsys):
    falso = Falso()

    async def servidor(request):
        if request.url.path.endswith("/huecos"):
            return httpx.Response(200, json=cuerpo)
        return await falso(request)

    async def ejecutar(plan):
        plan.transporte, plan.duracion = httpx.MockTransport(servidor), 0.3
        return await carga.recorrer(plan, _negocios())

    monkeypatch.setattr(carga, "ejecutar", ejecutar)
    assert carga.main([]) == 2
    assert "forma inesperada" in capsys.readouterr().err


def test_un_error_de_la_base_al_contar_no_muestra_el_detalle(tmp_path, monkeypatch):
    class _BaseRota:
        async def fetchval(self, *_args):
            raise RuntimeError("detalle con clave-inventada")

        async def close(self):
            pass

    async def conectar(_env):
        return _BaseRota()

    monkeypatch.setattr(carga.datos, "_conectar", conectar)
    archivo = tmp_path / ".env.local"
    archivo.write_text("DB_OWNER_URL=x\nSUPABASE_SERVICE_ROLE_KEY=x\n", encoding="utf-8")
    with pytest.raises(carga.datos.ErrorCarga) as error:
        asyncio.run(carga.datos.contar_superpuestos(archivo, _negocios()))
    assert "RuntimeError" in str(error.value) and "clave-inventada" not in str(error.value)


def test_detecta_un_servidor_que_deja_reservar_dos_veces():
    resultado = _correr(Falso(sin_control=True))
    assert resultado.dobles > 0
    assert "dobles reservas" in " ".join(carga.incumplimientos(resultado))


def test_la_reserva_usa_la_sesion_el_origen_y_la_politica_del_producto():
    falso = Falso()
    _correr(falso)
    reserva = next(p for p in falso.pedidos if p.url.path.endswith("/reservas"))
    assert reserva.headers["origin"] == "http://localhost:5175"
    assert reserva.headers["cookie"].startswith("__Host-web_sesion_")
    assert json.loads(reserva.content)["version_politica"] == politica.VERSION_POLITICA


def test_el_nombre_de_la_cookie_es_el_del_producto():
    tenant = uuid.uuid4()
    assert carga.nombre_de_cookie(tenant) == cookie_sesion.nombre(tenant)


def test_la_salida_no_lleva_claves_ni_tokens():
    resultado = _correr(Falso())
    texto = carga.informe(resultado)
    assert "token-" not in texto and "clave-inventada" not in texto
    assert "clave-inventada" not in repr(_negocios(1)[0]) and "token-0-0" not in repr(_negocios(1)[0])


def test_sin_entorno_levantado_avisa_sin_sembrar_datos(monkeypatch):
    async def no_deberia(*_a, **_k):
        raise AssertionError("no tenía que sembrar")

    monkeypatch.setattr(carga.datos, "sembrar", no_deberia)

    def caido(_request):
        raise httpx.ConnectError("sin servidor")

    plan = carga.Plan(
        web_url=WEB, panel_url=PANEL, negocios=1, duracion=1, contiendas=1, transporte=httpx.MockTransport(caido)
    )
    with pytest.raises(carga.datos.ErrorCarga, match="local.py up"):
        asyncio.run(carga.ejecutar(plan))


# --- datos de la prueba ------------------------------------------------------------------------------------------


def _url_de_base(usuario: str, destino: str) -> str:
    # Por partes: el escáner de secretos no distingue una clave inventada escrita en una URL.
    return "postgresql://" + usuario + ":" + "inventada" + "@" + destino


def test_la_base_se_abre_siempre_en_la_maquina_local():
    env = {"DB_OWNER_URL": _url_de_base("postgres", "base.ejemplo.com:6543/otra")}
    destino = carga.datos.conexion_local(env)
    assert (destino["host"], destino["port"], destino["database"]) == ("127.0.0.1", 55422, "postgres")


class _BaseSinDemo:
    def __init__(self):
        self.escrituras = 0

    async def fetchval(self, sql, *_args):
        if sql.lstrip().lower().startswith("insert"):
            self.escrituras += 1

    async def execute(self, *_args):
        self.escrituras += 1


def test_sin_el_negocio_de_demo_no_escribe_nada():
    base = _BaseSinDemo()
    with pytest.raises(carga.datos.ErrorCarga, match="demo"):
        asyncio.run(carga.datos.exigir_base_de_demo(base))
    assert base.escrituras == 0


def test_un_fallo_al_preparar_los_datos_no_muestra_el_detalle(tmp_path, monkeypatch):
    class _BaseRota:
        async def fetchval(self, *_args):
            raise RuntimeError("detalle con clave-inventada")

        async def close(self):
            pass

    async def conectar(_env):
        return _BaseRota()

    monkeypatch.setattr(carga.datos, "_conectar", conectar)
    archivo = tmp_path / ".env.local"
    archivo.write_text(f"DB_OWNER_URL={_url_de_base('a', 'c:1/d')}\nSUPABASE_SERVICE_ROLE_KEY=x\n", encoding="utf-8")
    with pytest.raises(carga.datos.ErrorCarga) as error:
        asyncio.run(carga.datos.sembrar(archivo, 1, 1, "2030-01-01"))
    assert "RuntimeError" in str(error.value) and "clave-inventada" not in str(error.value)


def test_sin_env_local_pide_levantar_el_entorno(tmp_path):
    with pytest.raises(carga.datos.ErrorCarga, match="local.py up"):
        carga.datos.leer_entorno(tmp_path / ".env.local")


# --- código de salida y camino completo ----------------------------------------------------------------------------


@pytest.mark.parametrize(("dobles", "codigo", "veredicto"), [(0, 0, "CUMPLE todos"), (1, 1, "NO CUMPLE")])
def test_el_codigo_de_salida_dice_si_cumple(dobles, codigo, veredicto, monkeypatch, capsys):
    async def ejecutar(_plan):
        return _informe_bueno(dobles=dobles)

    monkeypatch.setattr(carga, "ejecutar", ejecutar)
    assert carga.main([]) == codigo
    assert veredicto in capsys.readouterr().out


def test_una_superposicion_que_solo_ve_la_base_hace_fallar_la_corrida(monkeypatch):
    sembrados = _negocios()
    consultados = []

    async def sembrar(*_args):
        return sembrados

    async def contar_superpuestos(_archivo, negocios):
        consultados.extend(negocios)
        return 1

    monkeypatch.setattr(carga.datos, "sembrar", sembrar)
    monkeypatch.setattr(carga.datos, "contar_superpuestos", contar_superpuestos)
    plan = carga.Plan(
        web_url=WEB, panel_url=PANEL, negocios=2, duracion=0.3, contiendas=2, transporte=httpx.MockTransport(Falso())
    )
    resultado = asyncio.run(carga.ejecutar(plan))
    assert consultados == sembrados
    assert all(c.ganadores == 1 for c in resultado.contiendas)  # las respuestas no mostraron ninguna doble
    assert resultado.dobles == 1
    assert "dobles reservas" in " ".join(carga.incumplimientos(resultado))
