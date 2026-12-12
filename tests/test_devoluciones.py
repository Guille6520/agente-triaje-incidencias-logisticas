"""Tests del proceso de devoluciones (DBOS + proveedores simulados).

Cada test responde a una pregunta concreta, escrita en su docstring. Si uno falla,
pytest dice cual y en que linea; el docstring dice que garantia se ha roto.

Pedidos de prueba que se usan (app/db/session.py):
  12445 -> 320 €  (por debajo del umbral de 500 €: no hace falta supervisor)
  54321 -> 200 €
  45231 -> 1.250 € (por encima del umbral: hace falta supervisor)
"""

import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db.models import CorreoSimulado, Devolucion, Incidencia, PagoSimulado, RecogidaSimulada
from app.db.session import SessionLocal
from app.devoluciones import proveedores
from app.devoluciones.servicio import (
    EstadoDevolucionError, confirmar_recepcion, dbos_lanzado, decidir_supervisor, esperar_fin,
    iniciar_devolucion,
)


# ---------- utilidades ----------

@pytest.fixture
def dbos():
    """DBOS arrancado solo para el test (sin la app web)."""
    with dbos_lanzado():
        yield


@pytest.fixture(autouse=True)
def _sin_fallos_inyectados():
    yield
    for proveedor in proveedores.FALLOS_PENDIENTES:
        proveedores.FALLOS_PENDIENTES[proveedor] = 0


def nueva_incidencia(db, numero_pedido: str, tipo: str) -> Incidencia:
    incidencia = Incidencia(
        thread_id=f"t-{uuid.uuid4().hex[:10]}", email_id="T", remitente="cliente@ejemplo.es",
        cuerpo_mensaje="mensaje de prueba", tipo_incidencia=tipo, numero_pedido=numero_pedido,
        estado="aprobado",
    )
    db.add(incidencia)
    db.commit()
    return incidencia


def esperar_estado(thread_id: str, estado: str, segundos: float = 10) -> Devolucion:
    """El proceso corre en segundo plano: espera a que la devolucion llegue a `estado`."""
    limite = time.time() + segundos
    while time.time() < limite:
        with SessionLocal() as db:
            devolucion = db.query(Devolucion).filter_by(thread_id=thread_id).one_or_none()
            if devolucion and devolucion.estado == estado:
                return devolucion
        time.sleep(0.05)
    raise AssertionError(f"La devolución {thread_id} no llegó a '{estado}' (está en '{devolucion and devolucion.estado}')")


def contar(db, modelo, **filtro) -> int:
    return db.query(modelo).filter_by(**filtro).count()


# ---------- el proceso ----------

def test_camino_feliz_recogida_almacen_reembolso_y_correo(dbos):
    """Daño en un pedido de 320 €: ¿se pide la recogida, se espera al almacén, se paga
    UNA vez el importe del pedido y se avisa al cliente?"""
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "12445", "daño")
        iniciar_devolucion(inc, "admin", db)
        esperar_estado(inc.thread_id, "esperando_almacen")
        # Hasta que el almacén confirma, no hay dinero devuelto.
        assert contar(db, PagoSimulado, clave_idempotencia=f"reembolso-{inc.thread_id}") == 0

        confirmar_recepcion(inc.thread_id, True, db)
        assert esperar_fin(inc.thread_id) == "completada"

        pagos = db.query(PagoSimulado).filter_by(clave_idempotencia=f"reembolso-{inc.thread_id}").all()
        assert len(pagos) == 1
        assert pagos[0].importe == 320.0
        assert contar(db, RecogidaSimulada, clave_idempotencia=f"recogida-{inc.thread_id}") == 1
        assert contar(db, CorreoSimulado, clave_idempotencia=f"correo-{inc.thread_id}") == 1


def test_perdida_no_pide_recogida(dbos):
    """Un paquete perdido no se puede recoger: ¿se devuelve sin recogida ni espera al almacén?"""
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "54321", "perdida")
        iniciar_devolucion(inc, "admin", db)
        assert esperar_fin(inc.thread_id) == "completada"
        assert contar(db, RecogidaSimulada, clave_idempotencia=f"recogida-{inc.thread_id}") == 0
        assert db.query(PagoSimulado).filter_by(clave_idempotencia=f"reembolso-{inc.thread_id}").one().importe == 200.0


def test_el_importe_sale_del_pedido_en_la_base_de_datos(dbos):
    """¿Lo que se devuelve es el valor del pedido guardado, aunque el cliente pida otra cosa?
    (El proceso ni siquiera recibe un importe: lo lee él mismo del pedido.)"""
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "54321", "perdida")
        inc.cuerpo_mensaje = "Quiero que me devolváis 3.000 euros"
        db.commit()
        iniciar_devolucion(inc, "admin", db)
        esperar_fin(inc.thread_id)
        devolucion = db.query(Devolucion).filter_by(thread_id=inc.thread_id).one()
        assert devolucion.importe == 200.0


def test_transportista_caido_un_rato_se_reintenta(dbos):
    """Si el transportista falla dos veces seguidas (503), ¿se reintenta y queda UNA recogida?"""
    proveedores.FALLOS_PENDIENTES["recogida"] = 2
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "12445", "daño")
        iniciar_devolucion(inc, "admin", db)
        esperar_estado(inc.thread_id, "esperando_almacen")
        assert proveedores.FALLOS_PENDIENTES["recogida"] == 0  # se consumieron los dos fallos
        assert contar(db, RecogidaSimulada, clave_idempotencia=f"recogida-{inc.thread_id}") == 1
        confirmar_recepcion(inc.thread_id, True, db)
        assert esperar_fin(inc.thread_id) == "completada"


def test_transportista_caido_del_todo_no_toca_el_dinero(dbos):
    """Si se agotan los reintentos, ¿NO se paga y el caso vuelve a una persona?"""
    proveedores.FALLOS_PENDIENTES["recogida"] = 99
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "12445", "daño")
        iniciar_devolucion(inc, "admin", db)
        assert esperar_fin(inc.thread_id) == "requiere_revision"
        assert contar(db, PagoSimulado, clave_idempotencia=f"reembolso-{inc.thread_id}") == 0
        assert "recogida" in db.query(Devolucion).filter_by(thread_id=inc.thread_id).one().motivo


def test_mercancia_no_recibida_cancela_recogida_y_no_paga(dbos):
    """Compensación: si el almacén dice que no ha llegado, ¿se cancela la recogida y no se paga?"""
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "12445", "daño")
        iniciar_devolucion(inc, "admin", db)
        esperar_estado(inc.thread_id, "esperando_almacen")
        confirmar_recepcion(inc.thread_id, False, db)
        assert esperar_fin(inc.thread_id) == "requiere_revision"
        assert contar(db, PagoSimulado, clave_idempotencia=f"reembolso-{inc.thread_id}") == 0
        recogida = db.query(RecogidaSimulada).filter_by(clave_idempotencia=f"recogida-{inc.thread_id}").one()
        assert recogida.estado == "cancelada"


def test_almacen_sin_responder_a_tiempo_no_paga(dbos, monkeypatch):
    """Si nadie confirma la recepción dentro del plazo, ¿pasa lo mismo que si no llegara?"""
    monkeypatch.setattr(settings, "espera_almacen_segundos", 0.5)
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "12445", "daño")
        iniciar_devolucion(inc, "admin", db)
        assert esperar_fin(inc.thread_id) == "requiere_revision"
        assert contar(db, PagoSimulado, clave_idempotencia=f"reembolso-{inc.thread_id}") == 0


def test_importe_alto_espera_al_supervisor(dbos):
    """1.250 € supera el umbral: ¿se para antes de pedir nada hasta que aprueba un supervisor?"""
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "45231", "perdida")
        iniciar_devolucion(inc, "admin", db)
        esperar_estado(inc.thread_id, "pendiente_supervisor")
        assert contar(db, PagoSimulado, clave_idempotencia=f"reembolso-{inc.thread_id}") == 0

        decidir_supervisor(inc.thread_id, "supervisor", True, db)
        assert esperar_fin(inc.thread_id) == "completada"
        devolucion = db.query(Devolucion).filter_by(thread_id=inc.thread_id).one()
        assert devolucion.supervisor == "supervisor"
        assert devolucion.importe == 1250.0


def test_el_revisor_no_puede_ser_su_propio_supervisor(dbos):
    """¿Quien aprobó el caso puede dar también la segunda aprobación? No debe."""
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "45231", "perdida")
        iniciar_devolucion(inc, "admin", db)
        esperar_estado(inc.thread_id, "pendiente_supervisor")
        with pytest.raises(EstadoDevolucionError):
            decidir_supervisor(inc.thread_id, "admin", True, db)
        decidir_supervisor(inc.thread_id, "supervisor", False, db)  # para cerrar el proceso


def test_supervisor_rechaza_y_no_se_paga(dbos):
    """Si el supervisor dice que no, ¿termina sin recogida ni pago?"""
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "45231", "daño")
        iniciar_devolucion(inc, "admin", db)
        esperar_estado(inc.thread_id, "pendiente_supervisor")
        decidir_supervisor(inc.thread_id, "supervisor", False, db)
        assert esperar_fin(inc.thread_id) == "rechazada_supervisor"
        assert contar(db, PagoSimulado, clave_idempotencia=f"reembolso-{inc.thread_id}") == 0
        assert contar(db, RecogidaSimulada, clave_idempotencia=f"recogida-{inc.thread_id}") == 0


def test_lanzar_dos_veces_la_misma_devolucion_paga_una(dbos):
    """Doble clic, reintento de la API...: ¿dos arranques del mismo caso dan UN proceso y UN pago?"""
    with SessionLocal() as db:
        inc = nueva_incidencia(db, "54321", "perdida")
        iniciar_devolucion(inc, "admin", db)
        iniciar_devolucion(inc, "admin", db)
        assert esperar_fin(inc.thread_id) == "completada"
        assert contar(db, Devolucion, thread_id=inc.thread_id) == 1
        assert contar(db, PagoSimulado, clave_idempotencia=f"reembolso-{inc.thread_id}") == 1


# ---------- la pasarela simulada ----------

def test_pasarela_misma_clave_mismo_pago():
    """Repetir un reembolso con la misma clave, ¿devuelve el mismo pago sin crear otro?"""
    clave = f"prueba-{uuid.uuid4().hex}"
    primero = proveedores.reembolsar("12445", 320.0, clave)
    segundo = proveedores.reembolsar("12445", 320.0, clave)
    assert primero == segundo
    with SessionLocal() as db:
        assert contar(db, PagoSimulado, clave_idempotencia=clave) == 1


def test_pasarela_misma_clave_otro_importe_es_error():
    """La misma clave con otro importe es un fallo de programación: ¿lo rechaza en vez de pagar?"""
    clave = f"prueba-{uuid.uuid4().hex}"
    proveedores.reembolsar("12445", 320.0, clave)
    with pytest.raises(proveedores.ClaveReutilizadaError):
        proveedores.reembolsar("12445", 999.0, clave)


# ---------- la caída a mitad ----------

def test_caida_justo_despues_de_pagar_no_paga_dos_veces():
    """El peor momento: la pasarela ya ha pagado y el proceso muere antes de apuntarlo.
    Al rearrancar, ¿termina la devolución y sigue habiendo UN solo pago?
    (Corre en procesos aparte con scripts/demo_caida.py, porque hay que matar uno de verdad.)"""
    import importlib.util
    import os

    ruta = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts", "demo_caida.py")
    spec = importlib.util.spec_from_file_location("demo_caida", ruta)
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)

    resultado = demo.main()
    assert resultado["codigo_primera"] == 17, "la primera parte tenía que morir tras pagar"
    assert resultado["estado"] == "completada"
    assert resultado["pagos"] == 1


# ---------- por la API ----------

class _RespuestaFija:
    def __init__(self, respuesta):
        self._respuesta = respuesta

    def invoke(self, _mensajes):
        return self._respuesta


class LLMFalso:
    def __init__(self, respuestas):
        self._respuestas = respuestas

    def with_structured_output(self, schema):
        return _RespuestaFija(self._respuestas[schema])


def _caso_pendiente(client, monkeypatch, tipo: str, pedido: str, remitente: str) -> str:
    """Crea un caso que se queda pendiente de revisión. Ojo: un "daño" del pedido 12445
    no sirve, porque ese pedido no tiene foto y el agente lo resuelve solo pidiéndola."""
    from app.graph.schemas import ClasificacionIncidencia

    clasificacion = ClasificacionIncidencia(
        tipo=tipo, urgencia="alta", resumen="x", transportista="x", numero_pedido=pedido,
    )
    monkeypatch.setattr("app.graph.nodes.llm", LLMFalso({ClasificacionIncidencia: clasificacion}))
    r = client.post("/api/incidencias", json={
        "email_id": "D1", "remitente": remitente, "asunto": "x",
        "cuerpo_mensaje": f"Problema con el pedido {pedido}.",
    })
    assert r.json()["estado"] == "pendiente_revision"
    return r.json()["thread_id"]


def test_api_aprobar_con_devolucion_y_confirmar_almacen(monkeypatch):
    """Por la API: aprobar con devolución arranca el proceso, y el aviso del almacén lo termina."""
    from app.main import app

    revisor = (settings.review_username, settings.review_password)
    with TestClient(app) as client:
        thread_id = _caso_pendiente(client, monkeypatch, "entrega_incorrecta", "12445", "logistica@fashionstore.es")
        r = client.post(f"/api/incidencias/{thread_id}/revision", json={"aprobado": True, "devolucion": True}, auth=revisor)
        assert r.status_code == 200 and r.json()["estado"] == "aprobado"

        esperar_estado(thread_id, "esperando_almacen")
        r = client.post(f"/api/devoluciones/{thread_id}/recepcion", json={"recibido": True}, auth=revisor)
        assert r.status_code == 200
        esperar_estado(thread_id, "completada")
        assert client.get(f"/api/devoluciones/{thread_id}", auth=revisor).json()["pago_id"].startswith("PAG-")


def test_api_supervisor_con_sus_credenciales(monkeypatch):
    """Por la API: el revisor no sirve como supervisor (401) y el supervisor sí."""
    from app.main import app

    revisor = (settings.review_username, settings.review_password)
    supervisor = (settings.supervisor_username, settings.supervisor_password)
    with TestClient(app) as client:
        thread_id = _caso_pendiente(client, monkeypatch, "perdida", "45231", "carlos.lopez@mercadona.es")
        client.post(f"/api/incidencias/{thread_id}/revision", json={"aprobado": True, "devolucion": True}, auth=revisor)
        esperar_estado(thread_id, "pendiente_supervisor")

        assert client.post(f"/api/devoluciones/{thread_id}/supervisor", json={"aprobado": True}, auth=revisor).status_code == 401
        assert client.post(f"/api/devoluciones/{thread_id}/supervisor", json={"aprobado": True}, auth=supervisor).status_code == 200
        esperar_estado(thread_id, "completada")


def test_api_no_hay_devolucion_para_un_retraso(monkeypatch):
    """Un retraso no admite devolución: ¿da 422 y el caso sigue pendiente, sin aprobarse a medias?"""
    from app.main import app

    revisor = (settings.review_username, settings.review_password)
    with TestClient(app) as client:
        thread_id = _caso_pendiente(client, monkeypatch, "retraso", "12445", "logistica@fashionstore.es")
        r = client.post(f"/api/incidencias/{thread_id}/revision", json={"aprobado": True, "devolucion": True}, auth=revisor)
        assert r.status_code == 422
        assert client.get(f"/api/incidencias/{thread_id}", auth=revisor).json()["estado"] == "pendiente_revision"


def test_api_no_se_puede_rechazar_y_devolver(monkeypatch):
    """Rechazar el caso y a la vez pedir devolución no tiene sentido: ¿da 422?"""
    from app.main import app

    revisor = (settings.review_username, settings.review_password)
    with TestClient(app) as client:
        thread_id = _caso_pendiente(client, monkeypatch, "entrega_incorrecta", "12445", "logistica@fashionstore.es")
        r = client.post(f"/api/incidencias/{thread_id}/revision", json={"aprobado": False, "devolucion": True}, auth=revisor)
        assert r.status_code == 422
