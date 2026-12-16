from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.schemas import (
    DecisionSupervisor, DevolucionOut, IncidenciaOut, MensajeEntrante, RecepcionAlmacen, RevisionRequest,
)
from app.api.security import requiere_revisor, requiere_supervisor
from app.db.models import Devolucion, Incidencia
from app.db.session import get_db
from app.devoluciones.servicio import (
    DevolucionNoPosibleError, EstadoDevolucionError, confirmar_recepcion, decidir_supervisor,
)
from app.graph.service import CasoNoPendienteError, procesar_mensaje, revisar_caso

router = APIRouter(prefix="/api", tags=["incidencias"])


@router.post("/incidencias", response_model=IncidenciaOut)
def crear_incidencia(mensaje: MensajeEntrante, request: Request, db: Session = Depends(get_db)):
    """Simula que llega una incidencia nueva -- en un sistema real esto seria
    el webhook de un ticketing, un correo entrante, lo que sea."""
    return procesar_mensaje(request.app.state.grafo, mensaje.model_dump(), db)


@router.get("/incidencias", response_model=list[IncidenciaOut])
def listar_incidencias(
    estado: str | None = None,
    db: Session = Depends(get_db),
    _revisor: str = Depends(requiere_revisor),
):
    consulta = db.query(Incidencia)
    if estado:
        consulta = consulta.filter_by(estado=estado)
    return consulta.order_by(Incidencia.creado_en.desc()).all()


@router.get("/incidencias/{thread_id}", response_model=IncidenciaOut)
def obtener_incidencia(
    thread_id: str,
    db: Session = Depends(get_db),
    _revisor: str = Depends(requiere_revisor),
):
    incidencia = db.query(Incidencia).filter_by(thread_id=thread_id).one_or_none()
    if incidencia is None:
        raise HTTPException(status_code=404, detail="No encontrada")
    return incidencia


@router.post("/incidencias/{thread_id}/revision", response_model=IncidenciaOut)
def revisar(
    thread_id: str,
    cuerpo: RevisionRequest,
    request: Request,
    db: Session = Depends(get_db),
    revisor: str = Depends(requiere_revisor),
):
    try:
        return revisar_caso(
            request.app.state.grafo, thread_id, cuerpo.aprobado, db,
            devolucion=cuerpo.devolucion, revisor=revisor,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CasoNoPendienteError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (DevolucionNoPosibleError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _devolucion_o_404(thread_id: str, db: Session) -> Devolucion:
    devolucion = db.query(Devolucion).filter_by(thread_id=thread_id).one_or_none()
    if devolucion is None:
        raise HTTPException(status_code=404, detail="No hay devolución para este caso")
    return devolucion


@router.get("/devoluciones/{thread_id}", response_model=DevolucionOut)
def obtener_devolucion(thread_id: str, db: Session = Depends(get_db), _revisor: str = Depends(requiere_revisor)):
    return _devolucion_o_404(thread_id, db)


@router.post("/devoluciones/{thread_id}/supervisor", response_model=DevolucionOut)
def supervisar(
    thread_id: str,
    cuerpo: DecisionSupervisor,
    db: Session = Depends(get_db),
    supervisor: str = Depends(requiere_supervisor),
):
    _devolucion_o_404(thread_id, db)
    try:
        return decidir_supervisor(thread_id, supervisor, cuerpo.aprobado, db)
    except EstadoDevolucionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/devoluciones/{thread_id}/recepcion", response_model=DevolucionOut)
def recepcion(
    thread_id: str,
    cuerpo: RecepcionAlmacen,
    db: Session = Depends(get_db),
    _revisor: str = Depends(requiere_revisor),
):
    """Simula el aviso del almacen: ha llegado (o no) la mercancia recogida."""
    _devolucion_o_404(thread_id, db)
    try:
        return confirmar_recepcion(thread_id, cuerpo.recibido, db)
    except EstadoDevolucionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
