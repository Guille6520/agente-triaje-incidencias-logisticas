"""Transportista, pasarela de pago y correo SIMULADOS. No hay dinero ni recogidas reales.

Se comportan como se comportan las APIs serias en lo que importa aqui:
- aceptan una clave de idempotencia: repetir una llamada con la misma clave devuelve
  lo mismo que la primera vez y no crea nada nuevo (asi trabaja, por ejemplo, Stripe);
- a veces fallan de forma pasajera (un 503), y entonces hay que reintentar.

Los fallos se inyectan a mano con `FALLOS_PENDIENTES`, para los tests y la demo.
"""

import uuid

from sqlalchemy.exc import IntegrityError

from app.db.models import CorreoSimulado, PagoSimulado, RecogidaSimulada
from app.db.session import SessionLocal


class ErrorTransitorio(Exception):
    """Un fallo pasajero del proveedor (timeout, 503...). Reintentar tiene sentido."""


class ClaveReutilizadaError(Exception):
    """La misma clave de idempotencia con datos distintos: es un error de programacion, no se reintenta."""


# Cuantos fallos pasajeros quedan por servir en cada proveedor antes de responder bien.
FALLOS_PENDIENTES = {"recogida": 0, "pago": 0, "correo": 0}


def _quiza_falla(proveedor: str) -> None:
    if FALLOS_PENDIENTES.get(proveedor, 0) > 0:
        FALLOS_PENDIENTES[proveedor] -= 1
        raise ErrorTransitorio(f"503 simulado del proveedor de {proveedor}")


def solicitar_recogida(numero_pedido: str, transportista: str, clave: str) -> str:
    _quiza_falla("recogida")
    with SessionLocal() as db:
        existente = db.query(RecogidaSimulada).filter_by(clave_idempotencia=clave).one_or_none()
        if existente:
            if existente.numero_pedido != numero_pedido:
                raise ClaveReutilizadaError(clave)
            return existente.id
        recogida = RecogidaSimulada(
            id=f"REC-{uuid.uuid4().hex[:8]}", clave_idempotencia=clave,
            numero_pedido=numero_pedido, transportista=transportista,
        )
        db.add(recogida)
        try:
            db.commit()
        except IntegrityError:  # otra llamada con la misma clave gano la carrera
            db.rollback()
            return db.query(RecogidaSimulada).filter_by(clave_idempotencia=clave).one().id
        return recogida.id


def cancelar_recogida(clave: str) -> None:
    with SessionLocal() as db:
        recogida = db.query(RecogidaSimulada).filter_by(clave_idempotencia=clave).one_or_none()
        if recogida and recogida.estado != "cancelada":
            recogida.estado = "cancelada"
            db.commit()


def reembolsar(numero_pedido: str, importe: float, clave: str) -> str:
    _quiza_falla("pago")
    with SessionLocal() as db:
        existente = db.query(PagoSimulado).filter_by(clave_idempotencia=clave).one_or_none()
        if existente:
            if existente.numero_pedido != numero_pedido or abs(existente.importe - importe) > 1e-9:
                raise ClaveReutilizadaError(clave)
            return existente.id
        pago = PagoSimulado(
            id=f"PAG-{uuid.uuid4().hex[:8]}", clave_idempotencia=clave,
            numero_pedido=numero_pedido, importe=importe,
        )
        db.add(pago)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return db.query(PagoSimulado).filter_by(clave_idempotencia=clave).one().id
        return pago.id


def enviar_correo(destinatario: str, asunto: str, cuerpo: str, clave: str) -> None:
    _quiza_falla("correo")
    with SessionLocal() as db:
        if db.query(CorreoSimulado).filter_by(clave_idempotencia=clave).one_or_none():
            return
        db.add(CorreoSimulado(clave_idempotencia=clave, destinatario=destinatario, asunto=asunto, cuerpo=cuerpo))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
