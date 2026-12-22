"""El update de Telegram se valida contra un esquema antes de usarse (`TelegramAdapter.parsear_update`).

Elección de `extra`: se IGNORAN los campos de más (Telegram agrega campos a su API sin avisar y un update válido no
puede rechazarse por eso). Se RECHAZAN los tipos incorrectos (un id que no es entero, un texto que no es texto) y los
campos requeridos ausentes: en ambos casos `parsear_update` levanta `UpdateInvalido`, cuyo mensaje no lleva el contenido
del update (solo el camino de los campos con problema). Un update válido que el bot no atiende (otro tipo de
evento, un chat que no es privado) devuelve `None`, no es un error.
"""

import pytest

from platform_notifications import MensajeEntrante, TelegramAdapter, UpdateInvalido


def _texto(**cambios):
    mensaje = {"message_id": 1, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "hola"}
    mensaje.update(cambios)
    return {"update_id": 5, "message": mensaje}


def _callback(**cambios):
    callback = {"id": "cb1", "from": {"id": 42}, "data": "ok", "message": {"chat": {"id": 42}}}
    callback.update(cambios)
    return {"update_id": 6, "callback_query": callback}


def _contacto(**cambios):
    contacto = {"phone_number": "+5491155550000", "user_id": 42}
    contacto.update(cambios)
    return {
        "update_id": 7,
        "message": {"chat": {"id": 42}, "from": {"id": 42}, "contact": contacto},
    }


# --- válidos ---------------------------------------------------------------------------------------------------------


def test_un_mensaje_de_texto_valido_se_parsea():
    m = TelegramAdapter.parsear_update(_texto())
    assert m == MensajeEntrante(canal="telegram", chat_id="42", usuario_id="42", texto="hola", update_id="5")


def test_un_contacto_propio_valido_se_parsea():
    m = TelegramAdapter.parsear_update(_contacto())
    assert m is not None and m.telefono_compartido == "+5491155550000" and m.update_id == "7"


def test_un_contacto_de_otra_persona_no_es_el_del_remitente():
    m = TelegramAdapter.parsear_update(_contacto(user_id=99))
    assert m is not None and m.telefono_compartido is None


def test_un_contacto_sin_user_id_es_valido_pero_no_propio():
    contacto = {"phone_number": "+1"}
    update = {"update_id": 7, "message": {"chat": {"id": 42}, "from": {"id": 42}, "contact": contacto}}
    m = TelegramAdapter.parsear_update(update)
    assert m is not None and m.telefono_compartido is None


def test_un_boton_valido_se_parsea():
    m = TelegramAdapter.parsear_update(_callback())
    assert m is not None and m.callback_data == "ok" and m.callback_id == "cb1" and m.chat_id == "42"


def test_un_boton_sin_mensaje_origen_usa_al_usuario_como_chat():
    update = {"update_id": 6, "callback_query": {"id": "c", "from": {"id": 8}, "data": "x"}}
    m = TelegramAdapter.parsear_update(update)
    assert m is not None and m.chat_id == "8" and m.usuario_id == "8"


@pytest.mark.parametrize(
    "update",
    [
        {"update_id": 1},
        {"update_id": 1, "edited_message": {"text": "x"}},
        {"update_id": 1, "message": {"chat": {"id": 1}}},  # sin texto ni contacto (una foto, un sticker)
        {"update_id": 1, "message": {"chat": {"id": 1}, "photo": [{"file_id": "x"}]}},
        {"update_id": 1, "callback_query": {"id": "c", "from": {"id": 1}}},  # un botón sin datos
    ],
)
def test_un_update_valido_que_no_se_atiende_devuelve_none(update):
    assert TelegramAdapter.parsear_update(update) is None


# --- campos inesperados: se ignoran ----------------------------------------------------------------------------------


def test_los_campos_de_mas_en_cada_nivel_se_ignoran():
    update = _texto(entities=[{"type": "bold"}], campo_nuevo={"a": [1, 2, 3]})
    update["nuevo_en_la_api"] = "x"
    update["message"]["chat"]["title_nuevo"] = "y"
    update["message"]["from"]["is_premium"] = True
    m = TelegramAdapter.parsear_update(update)
    assert m is not None and m.texto == "hola"


def test_un_campo_inesperado_enorme_se_ignora_sin_costo():
    update = _texto(relleno="x" * 900_000)
    assert TelegramAdapter.parsear_update(update) is not None


def test_un_campo_inesperado_con_anidado_profundo_se_ignora():
    profundo: dict = {}
    nodo = profundo
    for _ in range(500):
        nodo["a"] = {}
        nodo = nodo["a"]
    assert TelegramAdapter.parsear_update(_texto(adjunto=profundo)) is not None


# --- inválidos: vacíos, tipos erróneos, faltantes y enormes ---------------------------------------------------


@pytest.mark.parametrize("payload", [{}, [], "x", "", None, 5, 1.5, True, [{"update_id": 1}]])
def test_un_payload_vacio_o_que_no_es_un_objeto_es_invalido(payload):
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(payload)


@pytest.mark.parametrize("update_id", ["5", 5.5, None, True, [5], {"a": 1}, -1, 2**70])
def test_update_id_que_no_es_un_entero_acotado_es_invalido(update_id):
    update = _texto()
    update["update_id"] = update_id
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(update)


def test_update_id_ausente_es_invalido():
    update = _texto()
    del update["update_id"]
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(update)


@pytest.mark.parametrize("mensaje", [1, "x", [1], True, []])
def test_message_que_no_es_un_objeto_es_invalido(mensaje):
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update({"update_id": 1, "message": mensaje})


@pytest.mark.parametrize("texto", [123, ["a"], {"a": 1}, True, "x" * 4097])
def test_texto_de_otro_tipo_o_mas_largo_que_el_maximo_de_telegram_es_invalido(texto):
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(_texto(text=texto))


@pytest.mark.parametrize(
    "chat", [{}, {"id": "42"}, {"id": 4.2}, {"id": None}, {"id": [42]}, {"id": 42, "type": 5}, "x", 7]
)
def test_chat_mal_formado_es_invalido(chat):
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(_texto(chat=chat))


def test_mensaje_sin_chat_es_invalido():
    update = _texto()
    del update["message"]["chat"]
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(update)


@pytest.mark.parametrize("autor", [{}, {"id": "42"}, {"id": None}, {"id": [1]}, "x", 3])
def test_autor_mal_formado_es_invalido(autor):
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(_texto(**{"from": autor}))


@pytest.mark.parametrize("telefono", [123, None, ["+1"], "9" * 200])
def test_contacto_con_telefono_invalido_es_invalido(telefono):
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(_contacto(phone_number=telefono))


@pytest.mark.parametrize("user_id", ["42", 4.2, [42], True])
def test_contacto_con_user_id_de_otro_tipo_es_invalido(user_id):
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(_contacto(user_id=user_id))


@pytest.mark.parametrize(
    "cambios", [{"data": 5}, {"data": ["x"]}, {"id": 7}, {"id": None}, {"from": {"id": "1"}}, {"data": "x" * 65}]
)
def test_boton_mal_formado_es_invalido(cambios):
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(_callback(**cambios))


@pytest.mark.parametrize("origen", [1, "x", [1, 2], True, {"chat": 4}, {"chat": {"id": "1"}}])
def test_boton_con_mensaje_de_origen_mal_formado_es_invalido(origen):
    with pytest.raises(UpdateInvalido):
        TelegramAdapter.parsear_update(_callback(message=origen))


def test_un_chat_que_no_es_privado_se_descarta_sin_ser_un_error():
    update = _texto(chat={"id": -10, "type": "supergroup"})
    assert TelegramAdapter.parsear_update(update) is None


# --- el error no filtra el contenido del update ----------------------------------------------------------------


def test_el_error_nombra_los_campos_pero_no_trae_sus_valores():
    secreto = "dato-personal-que-no-debe-salir"
    with pytest.raises(UpdateInvalido) as e:
        TelegramAdapter.parsear_update(_texto(chat={"id": secreto}, text=secreto + "x" * 5000))
    assert secreto not in str(e.value) and secreto not in repr(e.value)
    assert "message.chat.id" in e.value.campos
    assert all(secreto not in campo for campo in e.value.campos)


def test_los_campos_del_error_estan_acotados():
    update = {"update_id": "x", "message": {"chat": {"id": "x"}, "from": {"id": "x"}, "text": 1}}
    with pytest.raises(UpdateInvalido) as e:
        TelegramAdapter.parsear_update(update)
    assert 1 <= len(e.value.campos) <= 10
