"""La devolucion como proceso duradero (DBOS).

El grafo de LangGraph decide y espera a una persona. Cuando esa persona aprueba una
devolucion, empieza este proceso, que es el que hace cosas con consecuencias:

    leer el pedido -> [supervisor si el importe es alto] -> pedir la recogida
    -> esperar a que el almacen confirme que ha llegado -> reembolsar -> avisar al cliente

DBOS apunta en la base de datos cada paso que termina. Si el proceso muere a mitad
(se cae el servidor, se reinicia el contenedor), al volver a arrancar retoma desde el
ultimo paso terminado y no repite los anteriores. El paso que estaba a medias SI se
repite, y por eso las llamadas que cuestan dinero llevan una clave de idempotencia:
repetirlas no paga dos veces.

Reglas que no dependen de ningun modelo:
- el importe sale del pedido en la base de datos, nunca de un texto del LLM;
- por encima de `umbral_doble_aprobacion` hace falta un supervisor distinto del revisor;
- si la mercancia no llega al almacen (o no se confirma a tiempo), no se paga:
  se cancela la recogida y el caso vuelve a una persona (compensacion, patron saga).
"""

import os

from dbos import DBOS

from app.config import settings
from app.db.models import Devolucion, Pedido
from app.db.session import SessionLocal
from app.devoluciones import proveedores

TEMA_SUPERVISOR = "supervisor"
TEMA_ALMACEN = "almacen"

# Tipos en los que hay mercancia que recoger antes de devolver el dinero.
TIPOS_CON_RECOGIDA = {"daño", "entrega_incorrecta"}
TIPOS_CON_DEVOLUCION = TIPOS_CON_RECOGIDA | {"perdida"}


def id_flujo(thread_id: str) -> str:
    """El id del proceso sale del caso: lanzar dos veces la devolucion del mismo caso
    no crea dos procesos, DBOS devuelve el que ya existe."""
    return f"devolucion-{thread_id}"


def _reintentable(exc: BaseException) -> bool:
    return isinstance(exc, proveedores.ErrorTransitorio)


_REINTENTOS = dict(
    retries_allowed=True, max_attempts=5, backoff_rate=2.0,
    interval_seconds=settings.reintento_segundos, should_retry=_reintentable,
)


def _punto_de_caida(nombre: str) -> None:
    """Solo para la demo y los tests: mata el proceso de golpe en un punto concreto,
    como si se fuera la luz. Sin la variable de entorno no hace nada."""
    if os.environ.get("CAIDA_DEMO") == nombre:
        os._exit(17)


@DBOS.step()
def leer_pedido(numero_pedido: str) -> dict:
    with SessionLocal() as db:
        pedido = db.get(Pedido, numero_pedido)
        if pedido is None:
            raise LookupError(f"No existe el pedido {numero_pedido}")
        return {"importe": pedido.valor, "transportista": pedido.transportista, "email": pedido.titular_email}


@DBOS.step()
def actualizar(thread_id: str, **campos) -> None:
    with SessionLocal() as db:
        devolucion = db.query(Devolucion).filter_by(thread_id=thread_id).one()
        for campo, valor in campos.items():
            setattr(devolucion, campo, valor)
        db.commit()


@DBOS.step(**_REINTENTOS)
def paso_recogida(numero_pedido: str, transportista: str, thread_id: str) -> str:
    return proveedores.solicitar_recogida(numero_pedido, transportista, clave=f"recogida-{thread_id}")


@DBOS.step()
def paso_cancelar_recogida(thread_id: str) -> None:
    proveedores.cancelar_recogida(clave=f"recogida-{thread_id}")


@DBOS.step(**_REINTENTOS)
def paso_reembolso(numero_pedido: str, importe: float, thread_id: str) -> str:
    pago_id = proveedores.reembolsar(numero_pedido, importe, clave=f"reembolso-{thread_id}")
    # Lo peor que puede pasar: la pasarela ya ha pagado y el proceso muere antes de
    # que DBOS lo apunte. Al rearrancar este paso se repite... con la misma clave.
    _punto_de_caida("tras_pago")
    return pago_id


@DBOS.step(**_REINTENTOS)
def paso_correo(email: str, numero_pedido: str, importe: float, thread_id: str) -> None:
    proveedores.enviar_correo(
        email,
        f"Devolución del pedido {numero_pedido}",
        f"Hemos tramitado la devolución de {importe:.2f} € del pedido {numero_pedido}. "
        "Verás el abono en tu medio de pago en unos días.",
        clave=f"correo-{thread_id}",
    )


def _a_revision(thread_id: str, motivo: str, cancelar_recogida: bool = False) -> str:
    if cancelar_recogida:
        paso_cancelar_recogida(thread_id)
    actualizar(thread_id, estado="requiere_revision", motivo=motivo)
    return "requiere_revision"


@DBOS.workflow()
def flujo_devolucion(thread_id: str, numero_pedido: str, tipo_incidencia: str, aprobado_por: str) -> str:
    pedido = leer_pedido(numero_pedido)
    importe = pedido["importe"]
    actualizar(thread_id, importe=importe)

    if importe > settings.umbral_doble_aprobacion:
        actualizar(thread_id, estado="pendiente_supervisor")
        respuesta = DBOS.recv(TEMA_SUPERVISOR, timeout_seconds=settings.espera_supervisor_segundos)
        if respuesta is None:
            return _a_revision(thread_id, "El supervisor no respondió a tiempo")
        if respuesta["supervisor"] == aprobado_por:
            # La API ya lo impide; esto es la segunda cerradura.
            return _a_revision(thread_id, "El supervisor no puede ser quien aprobó el caso")
        if not respuesta["aprobado"]:
            actualizar(thread_id, estado="rechazada_supervisor", supervisor=respuesta["supervisor"])
            return "rechazada_supervisor"
        actualizar(thread_id, supervisor=respuesta["supervisor"])

    if tipo_incidencia in TIPOS_CON_RECOGIDA:
        try:
            recogida_id = paso_recogida(numero_pedido, pedido["transportista"], thread_id)
        except Exception as exc:  # reintentos agotados u otro fallo: no se toca el dinero
            return _a_revision(thread_id, f"No se pudo pedir la recogida: {type(exc).__name__}")
        actualizar(thread_id, estado="esperando_almacen", recogida_id=recogida_id)

        aviso = DBOS.recv(TEMA_ALMACEN, timeout_seconds=settings.espera_almacen_segundos)
        if aviso is None:
            return _a_revision(thread_id, "El almacén no confirmó la recepción a tiempo", cancelar_recogida=True)
        if not aviso["recibido"]:
            return _a_revision(thread_id, "El almacén no ha recibido la mercancía", cancelar_recogida=True)

    try:
        pago_id = paso_reembolso(numero_pedido, importe, thread_id)
    except Exception as exc:
        return _a_revision(thread_id, f"La pasarela no aceptó el reembolso: {type(exc).__name__}")
    actualizar(thread_id, estado="reembolsado", pago_id=pago_id)

    try:
        paso_correo(pedido["email"], numero_pedido, importe, thread_id)
    except Exception as exc:
        # El dinero ya esta devuelto: no se deshace, solo se avisa de que falta el correo.
        actualizar(thread_id, motivo=f"Reembolsado, pero el correo falló: {type(exc).__name__}")
        return "reembolsado"
    actualizar(thread_id, estado="completada")
    return "completada"
