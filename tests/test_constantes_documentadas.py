"""Las constantes que citan los documentos son las del código.

Rango y valor por defecto de la anticipación máxima de reserva, y ventana de reautenticación del segundo factor de
cada backend. Si alguien cambia el valor en el código y no en el texto (o al revés), este test falla.
"""

import re
from pathlib import Path

from admin_backend import config as config_admin
from dashboard_backend import cambio_email
from dashboard_backend import config as config_dashboard
from turnos_dominio import settings_tenant as dominio
from turnos_negocio.turnos_cancelados import MAX_TURNOS_AGRUPADOS
from turnos_sesion.reautenticacion import REAUTENTICACION_TOTP_DEFECTO_SEG
from web_backend import acceso, datos_propios, esquemas_reportes, huecos

RAIZ = Path(__file__).resolve().parent.parent

MINIMO_ANTICIPACION, MAXIMO_ANTICIPACION = dominio.RANGOS_ENTEROS_SETTINGS[dominio.CLAVE_ANTICIPACION_MAXIMA]
DEFECTO_ANTICIPACION = dominio.ANTICIPACION_MAXIMA_DEFECTO_DIAS


def _texto(ruta: str) -> str:
    return (RAIZ / ruta).read_text(encoding="utf-8")


def _citas(ruta: str, patron: str) -> list[tuple[int, ...]]:
    """Todos los grupos numéricos de cada coincidencia del patrón; falla si el documento ya no cita nada."""
    encontradas = [tuple(int(g) for g in m.groups()) for m in re.finditer(patron, _texto(ruta))]
    assert encontradas, f"{ruta} no cita la constante que busca {patron!r}"
    return encontradas


def test_el_rango_y_el_default_de_la_anticipacion_maxima_son_los_del_codigo():
    esperado = (MINIMO_ANTICIPACION, MAXIMO_ANTICIPACION, DEFECTO_ANTICIPACION)
    assert esperado == (1, 365, 90)
    en_arquitectura = _citas("ARCHITECTURE.md", r"'booking_max_advance_days' \(entero (\d+)-(\d+), default (\d+)")
    en_web_backend = _citas(
        "apps/web-backend/README.md", r"`booking_max_advance_days`, de (\d+) a (\d+) días, (\d+) si no la configuró"
    )
    assert set(en_arquitectura) == {esperado}
    assert set(en_web_backend) == {esperado}


def test_el_default_de_la_anticipacion_maxima_citado_en_prosa_es_el_del_codigo():
    patron = r"(?:anticipación máxima[^.\n]{0,120}?|`booking_max_advance_days`[^.\n]{0,40}?)(\d+) días por defecto"
    for ruta in ("ARCHITECTURE.md", "apps/web-backend/README.md"):
        assert {c[0] for c in _citas(ruta, patron)} == {DEFECTO_ANTICIPACION}, ruta


def test_la_ventana_de_reautenticacion_del_panel_admin_es_la_del_codigo():
    defecto = REAUTENTICACION_TOTP_DEFECTO_SEG
    minimo, maximo = config_admin.REAUTENTICACION_TOTP_MIN_SEG, config_admin.REAUTENTICACION_TOTP_MAX_SEG
    assert (defecto, minimo, maximo) == (300, 30, 1800)
    assert set(_citas("ARCHITECTURE.md", r"`REAUTENTICACION_TOTP_SEG` \((\d+) por defecto; de (\d+) a (\d+)\)")) == {
        (defecto, minimo, maximo)
    }
    assert set(
        _citas("apps/admin-backend/README.md", r"\| `REAUTENTICACION_TOTP_SEG` \| (\d+) \|[^|]*\(de (\d+) a (\d+);")
    ) == {(defecto, minimo, maximo)}
    assert set(_citas("docs/deploy.md", r"resetear el TOTP del owner \(entre (\d+) y (\d+)\)")) == {(minimo, maximo)}


def test_la_ventana_de_reautenticacion_del_dashboard_es_la_del_codigo():
    defecto = REAUTENTICACION_TOTP_DEFECTO_SEG
    minimo, maximo = config_dashboard.REAUTENTICACION_TOTP_MIN_SEG, config_dashboard.REAUTENTICACION_TOTP_MAX_SEG
    assert (defecto, minimo, maximo) == (300, 30, 43200)
    assert set(
        _citas("ARCHITECTURE.md", r"ventana de (\d+) s por defecto, `REAUTENTICACION_TOTP_SEG`, entre (\d+) y (\d+)")
    ) == {(defecto, minimo, maximo)}
    assert set(
        _citas("apps/dashboard-backend/README.md", r"\| `REAUTENTICACION_TOTP_SEG` \| (\d+) \|[^|]*\(de (\d+) a (\d+);")
    ) == {(defecto, minimo, maximo)}
    assert set(_citas("docs/deploy.md", r"cambiar la propia contraseña \(entre (\d+) y (\d+)\)")) == {(minimo, maximo)}
    assert set(_citas("docs/deploy.md", r"(\d+) por defecto; fuera de rango el servicio no arranca")) == {(defecto,)}


def test_el_tope_de_cambios_de_datos_propios_del_modelo_de_amenazas_es_el_del_codigo():
    citas = _citas("docs/seguridad/modelo-amenazas.md", r"(\d+) pedidos de cambio por ficha y por hora")
    assert set(citas) == {(datos_propios.MAX_CAMBIOS_DE_DATOS_HORA,)}


def test_cada_cita_suelta_de_la_anticipacion_maxima_es_la_del_codigo():
    """Las frases que repiten el default o el rango fuera de las tablas de settings."""
    por_defecto = [
        ("ARCHITECTURE.md", r"`booking_max_advance_days`, default \*\*(\d+)\*\* días"),
        ("ARCHITECTURE.md", r"anticipacion_maxima_dias`, con (\d+) si la clave falta"),
        ("ARCHITECTURE.md", r"el del negocio o (\d+) si no lo configuró"),
        ("apps/dashboard-backend/README.md", r"entero de 1 a 365, (\d+) si no se configuró"),
        ("apps/dashboard-frontend/README.md", r"entero de 1 a 365 días, (\d+) por defecto"),
    ]
    for ruta, patron in por_defecto:
        assert {c[0] for c in _citas(ruta, patron)} == {DEFECTO_ANTICIPACION}, (ruta, patron)
    rangos = [
        ("ARCHITECTURE.md", r"0-1440 y (1)-(365), validados por trigger"),
        ("ARCHITECTURE.md", r"no entero o fuera de (1)-(365) es 422"),
        ("apps/dashboard-backend/README.md", r"entero de (1) a (365), \d+ si no se configuró"),
        ("apps/dashboard-frontend/README.md", r"entero de (1) a (365) días, \d+ por defecto"),
    ]
    for ruta, patron in rangos:
        assert set(_citas(ruta, patron)) == {(MINIMO_ANTICIPACION, MAXIMO_ANTICIPACION)}, (ruta, patron)


def test_la_ventana_de_reautenticacion_citada_en_prosa_partida_en_lineas_es_la_del_codigo():
    patron = r"`REAUTENTICACION_TOTP_SEG`,\s+(\d+)\s+por\s+defecto"
    assert {c[0] for c in _citas("apps/dashboard-backend/README.md", patron)} == {REAUTENTICACION_TOTP_DEFECTO_SEG}


def test_otras_constantes_citadas_en_los_documentos_son_las_del_codigo():
    casos = [
        ("apps/dashboard-backend/README.md", r"Hasta (\d+) por pedido", MAX_TURNOS_AGRUPADOS),
        ("apps/web-backend/README.md", r"hasta (\d+) días por pedido", huecos.MAX_DIAS_RANGO),
        ("ARCHITECTURE.md", r"por ventanas de hasta (\d+) días", huecos.MAX_DIAS_RANGO),
        ("apps/web-backend/README.md", r"vigencia_minutos: (\d+)", acceso.VIGENCIA_VERIFICACION_SEG // 60),
        ("ARCHITECTURE.md", r"verificado hace menos de (\d+) minutos", acceso.VIGENCIA_VERIFICACION_SEG // 60),
        ("ARCHITECTURE.md", r"hash del token, (\d+) horas, una sola vigente", cambio_email.VIGENCIA_HORAS),
        (
            "ARCHITECTURE.md",
            r"una sola vigente por persona, (\d+) pedidos por hora",
            cambio_email.LIMITE_SOLICITUDES_POR_HORA,
        ),
    ]
    for ruta, patron, valor in casos:
        assert {c[0] for c in _citas(ruta, patron)} == {valor}, (ruta, patron)


def test_el_readme_del_admin_frontend_describe_la_reautenticacion_con_codigo():
    texto = _texto("apps/admin-frontend/README.md")
    assert "## Reautenticación con código TOTP" in texto
    assert "reautenticacion_requerida" in texto
    acciones = (
        "dar de\nbaja y reactivar",
        "reenviar la invitación",
        "descartar una limpieza",
        "cambiar el slug",
        "bot de Telegram",
        "settings",
        "reset-totp",
    )
    for accion in acciones:
        assert accion in texto, f"el README del admin-frontend ya no menciona: {accion}"


def test_el_readme_del_web_frontend_describe_la_denuncia_de_un_negocio():
    texto = _texto("apps/web-frontend/README.md")
    assert "## Denunciar un negocio" in texto
    assert "`reportes.ts`: `denunciarNegocio`" in texto
    datos = (
        "suplantacion",
        "contenido_inapropiado",
        "fraude",
        "spam",
        "turnstile_token",
        "REPORTES_EMAIL_DESTINO",
        "429",
        "422",
    )
    for dato in datos:
        assert dato in texto, f"el README del web-frontend ya no menciona: {dato}"
    ruta = "apps/web-frontend/README.md"
    assert {c[0] for c in _citas(ruta, r"hasta (\d+) caracteres")} == {esquemas_reportes.MAX_LARGO_TEXTO}
    assert {c[0] for c in _citas(ruta, r"al menos (\d+) caracteres")} == {esquemas_reportes.MIN_LARGO_TEXTO_OTRO}


def test_los_documentos_del_dashboard_y_del_reset_totp_describen_el_comportamiento_real():
    assert "un aviso por pedido" in _texto("apps/dashboard-frontend/README.md")
    assert "no se navega a `/mfa/verificar`" in _texto("apps/dashboard-frontend/README.md")
    assert "(también con `null`) exige ser owner" in _texto("apps/dashboard-backend/README.md")
    for ruta in ("ARCHITECTURE.md", "apps/admin-backend/README.md", "docs/reset-totp-owner.md"):
        assert "sesiones_no_cerradas_tras_borrar" in _texto(ruta), f"{ruta} no documenta el 502 del cierre final"


def test_architecture_describe_el_aviso_unico_por_pedido_de_la_cancelacion_en_bloque():
    texto = _texto("ARCHITECTURE.md")
    assert "encola el mismo aviso `turno_cancelado` que la cancelación individual" not in texto
    assert "un solo aviso `turno_cancelado` por pedido" in texto
    assert "el aviso individual sale solo si se cancela un único turno" in texto


def test_architecture_separa_el_reset_del_totp_del_parrafo_de_la_reautenticacion():
    parrafos = _texto("ARCHITECTURE.md").split("\n\n")
    reset = [p for p in parrafos if p.startswith("**El reset del TOTP de un owner")]
    assert len(reset) == 1
    assert "La regla vive en `turnos_sesion/reautenticacion.py`" not in reset[0]
    assert any("La regla vive en `turnos_sesion/reautenticacion.py`" in p for p in parrafos)
