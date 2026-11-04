"""Cuando el LLM (o Clef) falla, el sistema escala a una persona como siempre, pero ahora tambien deja el motivo
en el log: antes un 403 de Groq pasaba sin que nadie se enterase."""

import logging

import pytest

from app.config import settings
from app.graph import clef
from app.graph.clef import ClefError, nodo_opinion_clef
from app.graph.nodes import clasificar, decidir, verificar


class LLMRoto:
    def with_structured_output(self, _schema):
        return self

    def invoke(self, _mensajes):
        raise PermissionError("Error code: 403 - Access denied. Please check your network settings.")


@pytest.fixture
def llm_roto(monkeypatch):
    monkeypatch.setattr("app.graph.nodes.llm", LLMRoto())


def _avisos(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


def test_clasificar_registra_el_fallo_y_escala(llm_roto, caplog):
    caplog.set_level(logging.WARNING)
    r = clasificar({"remitente": "a@b.es", "asunto": "x", "cuerpo_mensaje": "El pedido 45231 no llega."})

    assert r["sospechoso"] is True and r["tipo_incidencia"] == "fuera_de_alcance"
    aviso = " ".join(_avisos(caplog))
    assert "clasificar" in aviso and "PermissionError" in aviso and "403" in aviso


def test_decidir_registra_el_fallo_y_escala(llm_roto, caplog):
    caplog.set_level(logging.WARNING)
    estado = {
        "tipo_incidencia": "retraso", "urgencia": "media", "sospechoso": False, "discrepancia": None,
        "pedido_existe": True, "titular_coincide": True, "tiene_foto": None, "numero_pedido": "45231",
        "resumen": "x", "cuerpo_mensaje": "x",
    }
    r = decidir(estado)

    assert r["puede_resolver"] is False
    assert "decidir" in " ".join(_avisos(caplog))


def test_verificar_registra_el_fallo_y_no_da_por_segura_la_respuesta(llm_roto, caplog):
    caplog.set_level(logging.WARNING)
    r = verificar({"respuesta_borrador": "Estimado cliente, hemos recibido su incidencia."})

    assert r["respuesta_segura"] is False
    assert "verificar" in " ".join(_avisos(caplog))


def test_clef_registra_el_fallo_y_sigue_sin_su_opinion(monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr(settings, "clef_modo", "sombra")

    def roto(*_, **__):
        raise ClefError("429: daily free allocation")

    monkeypatch.setattr(clef, "evaluar", roto)
    r = nodo_opinion_clef({"asunto": "x", "cuerpo_mensaje": "y"})

    assert r == {"clef_estado": "error"}
    aviso = " ".join(_avisos(caplog))
    assert "Clef" in aviso and "ClefError" in aviso


def test_el_aviso_no_incluye_el_texto_del_cliente(llm_roto, caplog):
    caplog.set_level(logging.WARNING)
    clasificar({"remitente": "cliente.secreto@correo.es", "asunto": "Asunto privado", "cuerpo_mensaje": "Mi DNI es 12345678Z"})

    aviso = " ".join(_avisos(caplog))
    assert "12345678Z" not in aviso and "cliente.secreto" not in aviso and "Asunto privado" not in aviso
