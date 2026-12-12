"""Demo (y test) de lo que pasa si el servidor muere en el peor momento de una devolucion:
justo despues de que la pasarela haya pagado y antes de que el proceso lo apunte.

    python scripts/demo_caida.py            # hace las dos partes y cuenta los pagos

1. Arranca, aprueba la devolucion del pedido 12445 (320 €, perdida: no hay recogida)
   y el proceso muere de golpe tras pagar (os._exit, como si se fuera la luz).
2. Arranca otra vez. DBOS retoma el proceso solo, repite el paso del pago con la
   misma clave de idempotencia, y la pasarela devuelve el pago que ya existia.

Al final tiene que haber exactamente UN pago. Usa bases SQLite propias en una carpeta
temporal, asi que no toca tus datos.
"""

import json
import os
import subprocess
import sys
import tempfile
import uuid

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _entorno(carpeta: str) -> dict:
    env = dict(os.environ)
    env.update({
        "DATABASE_URL": f"sqlite:///{carpeta}/negocio.db",
        "DBOS_DATABASE_URL": f"sqlite:///{carpeta}/dbos.sqlite",
        "POSTGRES_DSN": "",
        "GROQ_API_KEY": env.get("GROQ_API_KEY") or "dummy",
        "PYTHONPATH": RAIZ,
    })
    env.pop("CAIDA_DEMO", None)
    return env


def parte(nombre: str, thread_id: str) -> None:
    """Lo que corre dentro de cada proceso hijo."""
    from app.db.models import Incidencia, PagoSimulado
    from app.db.session import SessionLocal, init_db
    from app.devoluciones.servicio import dbos_lanzado, esperar_fin, iniciar_devolucion

    init_db()
    with dbos_lanzado(), SessionLocal() as db:
        if nombre == "primera":
            incidencia = Incidencia(
                thread_id=thread_id, email_id="demo", remitente="logistica@fashionstore.es",
                cuerpo_mensaje="El pedido 12445 no ha llegado nunca.", tipo_incidencia="perdida",
                numero_pedido="12445", estado="aprobado",
            )
            db.add(incidencia)
            db.commit()
            iniciar_devolucion(incidencia, "admin", db)
        estado = esperar_fin(thread_id)  # en la primera parte no se llega aqui: muere antes
        pagos = db.query(PagoSimulado).filter_by(numero_pedido="12445").count()
        print(json.dumps({"estado": estado, "pagos": pagos}))


def main() -> dict:
    carpeta = tempfile.mkdtemp(prefix="demo_caida_")
    thread_id = f"demo-{uuid.uuid4().hex[:8]}"
    env = _entorno(carpeta)

    print("1) Aprobando la devolución; el proceso morirá justo después de pagar...")
    primera = subprocess.run(
        [sys.executable, __file__, "primera", thread_id],
        env={**env, "CAIDA_DEMO": "tras_pago"}, cwd=RAIZ, capture_output=True, text=True,
    )
    print(f"   El proceso terminó con código {primera.returncode} (17 = caída simulada)")

    print("2) Arrancando de nuevo: DBOS retoma el proceso donde iba...")
    segunda = subprocess.run(
        [sys.executable, __file__, "segunda", thread_id], env=env, cwd=RAIZ, capture_output=True, text=True,
    )
    lineas = [l for l in segunda.stdout.splitlines() if l.startswith("{")]
    if segunda.returncode != 0 or not lineas:
        print(segunda.stderr[-2000:])
        raise SystemExit("La segunda parte falló")
    resultado = json.loads(lineas[-1])
    resultado["codigo_primera"] = primera.returncode
    print(f"   Estado final: {resultado['estado']}. Pagos hechos: {resultado['pagos']}")
    return resultado


if __name__ == "__main__":
    if len(sys.argv) == 3:
        parte(sys.argv[1], sys.argv[2])
    else:
        main()
