"""Puente entre la API y el proceso duradero de devoluciones."""

from contextlib import contextmanager

from dbos import DBOS, SetWorkflowID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Devolucion, Incidencia, Pedido
from app.devoluciones.flujo import (
    TEMA_ALMACEN, TEMA_SUPERVISOR, TIPOS_CON_DEVOLUCION, flujo_devolucion, id_flujo,
)


class DevolucionNoPosibleError(Exception):
    """El caso no admite devolucion (tipo, pedido inexistente...). Se comprueba ANTES de aprobar."""


class EstadoDevolucionError(Exception):
    """La devolucion no esta en el paso que la accion necesita."""


@contextmanager
def dbos_lanzado():
    """Arranca DBOS para la vida de la app. Al lanzar, DBOS retoma solo los procesos
    que se quedaron a medias la ultima vez (por una caida o un reinicio)."""
    DBOS(config={
        "name": "triaje-devoluciones",
        "system_database_url": settings.dbos_url,
        "notification_listener_polling_interval_sec": 0.1,
    })
    DBOS.launch()
    try:
        yield
    finally:
        DBOS.destroy()


def comprobar_devolucion_posible(incidencia: Incidencia, db: Session) -> None:
    if incidencia.tipo_incidencia not in TIPOS_CON_DEVOLUCION:
        raise DevolucionNoPosibleError(
            f"Una incidencia de tipo '{incidencia.tipo_incidencia}' no admite devolución"
        )
    if not incidencia.numero_pedido or db.get(Pedido, incidencia.numero_pedido) is None:
        raise DevolucionNoPosibleError("El pedido no existe en la base de datos")


def iniciar_devolucion(incidencia: Incidencia, revisor: str, db: Session) -> Devolucion:
    devolucion = db.query(Devolucion).filter_by(thread_id=incidencia.thread_id).one_or_none()
    if devolucion is None:
        devolucion = Devolucion(
            thread_id=incidencia.thread_id, numero_pedido=incidencia.numero_pedido,
            tipo_incidencia=incidencia.tipo_incidencia, aprobado_por=revisor,
        )
        db.add(devolucion)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            devolucion = db.query(Devolucion).filter_by(thread_id=incidencia.thread_id).one()
    # Mismo id de proceso para el mismo caso: lanzarlo dos veces no crea un segundo proceso.
    with SetWorkflowID(id_flujo(incidencia.thread_id)):
        DBOS.start_workflow(
            flujo_devolucion, incidencia.thread_id, devolucion.numero_pedido,
            devolucion.tipo_incidencia, devolucion.aprobado_por,
        )
    db.refresh(devolucion)
    return devolucion


def _devolucion(thread_id: str, db: Session) -> Devolucion:
    devolucion = db.query(Devolucion).filter_by(thread_id=thread_id).one_or_none()
    if devolucion is None:
        raise LookupError(f"No hay devolución para {thread_id}")
    return devolucion


def decidir_supervisor(thread_id: str, supervisor: str, aprobado: bool, db: Session) -> Devolucion:
    devolucion = _devolucion(thread_id, db)
    if devolucion.estado != "pendiente_supervisor":
        raise EstadoDevolucionError(f"La devolución está en estado '{devolucion.estado}'")
    if supervisor == devolucion.aprobado_por:
        raise EstadoDevolucionError("Quien aprobó el caso no puede ser también el supervisor")
    DBOS.send(id_flujo(thread_id), {"supervisor": supervisor, "aprobado": aprobado}, TEMA_SUPERVISOR)
    return devolucion


def confirmar_recepcion(thread_id: str, recibido: bool, db: Session) -> Devolucion:
    """En un sistema real esto lo dispararia el escaner del almacen al recibir el bulto."""
    devolucion = _devolucion(thread_id, db)
    if devolucion.estado != "esperando_almacen":
        raise EstadoDevolucionError(f"La devolución está en estado '{devolucion.estado}'")
    DBOS.send(id_flujo(thread_id), {"recibido": recibido}, TEMA_ALMACEN)
    return devolucion


def esperar_fin(thread_id: str) -> str:
    """Bloquea hasta que el proceso termina y devuelve su estado final. Para tests y scripts."""
    return DBOS.retrieve_workflow(id_flujo(thread_id)).get_result()
