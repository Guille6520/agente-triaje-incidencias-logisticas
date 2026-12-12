import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.config import settings

security = HTTPBasic()


def requiere_revisor(credenciales: HTTPBasicCredentials = Depends(security)) -> str:
    """Protege el panel de revision y los endpoints que aprueban casos.
    Basic auth a secas: para un panel de un solo rol no hace falta montar gestion de usuarios."""
    usuario_ok = secrets.compare_digest(credenciales.username, settings.review_username)
    password_ok = secrets.compare_digest(credenciales.password, settings.review_password)
    if not (usuario_ok and password_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales incorrectas",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credenciales.username


def requiere_supervisor(credenciales: HTTPBasicCredentials = Depends(security)) -> str:
    """Segunda llave para devoluciones por encima del umbral: otra persona, otras credenciales."""
    usuario_ok = secrets.compare_digest(credenciales.username, settings.supervisor_username)
    password_ok = secrets.compare_digest(credenciales.password, settings.supervisor_password)
    if not (usuario_ok and password_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales incorrectas",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credenciales.username
