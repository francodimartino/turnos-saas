"""Una sesión cerrada deja de valer aunque su access token siga vigente: el backend la recuerda hasta que venza."""

import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from platform_auth import NoAutenticado, SesionesRevocadas, VerificadorJWT

AUD = "authenticated"


class _Jwks:
    def __init__(self, clave):
        self._clave = clave

    def get_signing_key_from_jwt(self, token):
        clave = self._clave

        class _K:
            key = clave

        return _K()


@pytest.fixture(scope="module")
def clave():
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def verificador(clave):
    return VerificadorJWT(algoritmos=["ES256"], audiencia=AUD, proveedor_clave=_Jwks(clave.public_key()))


def _token(clave, **extra):
    claims = {
        "sub": str(uuid.uuid4()),
        "aud": AUD,
        "role": "authenticated",
        "exp": int(time.time()) + 300,
        "session_id": str(uuid.uuid4()),
    }
    claims.update(extra)
    return jwt.encode({k: v for k, v in claims.items() if v is not ...}, clave, algorithm="ES256")


def test_la_identidad_trae_el_id_de_la_sesion_y_cuando_vence(verificador, clave):
    sesion = str(uuid.uuid4())
    ident = verificador.verificar(_token(clave, session_id=sesion, exp=int(time.time()) + 100))
    assert str(ident.session_id) == sesion
    assert ident.expira_en is not None and ident.expira_en > time.time()


def test_un_session_id_ilegible_o_ausente_no_rompe_nada(verificador, clave):
    assert verificador.verificar(_token(clave, session_id=...)).session_id is None
    assert verificador.verificar(_token(clave, session_id="no-es-uuid")).session_id is None
    assert verificador.verificar(_token(clave, session_id=12345)).session_id is None


def test_el_token_de_una_sesion_revocada_da_401_y_los_de_otras_siguen_valiendo(verificador, clave):
    token = _token(clave)
    otro = _token(clave)
    verificador.revocar(verificador.verificar(token))
    with pytest.raises(NoAutenticado):
        verificador.verificar(token)
    assert verificador.verificar(otro).session_id is not None


def test_revocar_una_identidad_sin_sesion_no_hace_nada(verificador, clave):
    token = _token(clave, session_id=...)
    verificador.revocar(verificador.verificar(token))
    assert verificador.verificar(token).session_id is None


def test_la_revocacion_se_olvida_cuando_el_token_ya_habria_vencido():
    ahora = [1000.0]
    registro = SesionesRevocadas(reloj=lambda: ahora[0])
    sesion = uuid.uuid4()
    registro.revocar(sesion, expira_en=1100.0)
    assert registro.esta_revocada(sesion)
    ahora[0] = 1101.0
    assert not registro.esta_revocada(sesion)
    assert len(registro) == 0


def test_el_registro_tiene_tope_y_descarta_primero_lo_vencido_y_despues_lo_mas_viejo():
    ahora = [0.0]
    registro = SesionesRevocadas(max_entradas=3, reloj=lambda: ahora[0])
    ids = [uuid.uuid4() for _ in range(5)]
    registro.revocar(ids[0], expira_en=10.0)
    registro.revocar(ids[1], expira_en=100.0)
    registro.revocar(ids[2], expira_en=100.0)
    ahora[0] = 20.0  # ids[0] ya venció: se descarta él y no uno vigente
    registro.revocar(ids[3], expira_en=100.0)
    assert [registro.esta_revocada(i) for i in ids[1:4]] == [True, True, True]
    registro.revocar(ids[4], expira_en=100.0)  # todo vigente y lleno: sale el más viejo
    assert len(registro) == 3 and registro.esta_revocada(ids[4]) and not registro.esta_revocada(ids[1])


def test_revocar_con_un_vencimiento_ya_pasado_o_invalido_no_acumula():
    registro = SesionesRevocadas(reloj=lambda: 500.0)
    registro.revocar(uuid.uuid4(), expira_en=400.0)
    registro.revocar(uuid.uuid4(), expira_en=float("nan"))
    assert len(registro) == 0


def test_la_sesion_cerrada_se_recuerda_al_menos_lo_que_dura_un_access_aunque_el_token_presentado_venza_antes(
    verificador, clave
):
    sesion = uuid.uuid4()
    corto = verificador.verificar(_token(clave, session_id=str(sesion), exp=int(time.time()) + 60))
    verificador.revocar(corto)
    # Un access más nuevo de la misma sesión (renovado antes del cierre) vence mucho después que el presentado.
    nuevo = _token(clave, session_id=str(sesion), exp=int(time.time()) + 3000)
    with pytest.raises(NoAutenticado):
        verificador.verificar(nuevo)
    assert verificador.sesiones_revocadas.esta_revocada(sesion)
