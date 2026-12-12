# Devoluciones con recogida y reembolso (DBOS)

Hasta aquí el agente decide y redacta. Si la persona que revisa pulsa **«Aprobar y devolver el dinero»** (o llama a la API con `"devolucion": true`), empieza un proceso que sí tiene consecuencias:

```
leer el pedido ─> [supervisor si pasa de 500 €] ─> pedir recogida ─> esperar al almacén ─> reembolsar ─> avisar al cliente
                                                        │                    │
                                                        └─ si falla o no llega: se cancela la recogida, NO se paga
                                                           y el caso vuelve a una persona (compensación)
```

Ese proceso lo lleva [DBOS](https://github.com/dbos-inc/dbos-transact-py), una librería de **ejecución duradera** que guarda cada paso terminado en el mismo PostgreSQL de la aplicación. No añade ningún servidor. Si el proceso muere a mitad (un reinicio, un despliegue, un corte), al arrancar retoma desde el último paso terminado.

Lo que no depende de ningún modelo:

- **El importe sale del pedido en la base de datos.** El proceso ni siquiera recibe un importe: lo lee él. Lo que pida el cliente en su mensaje no cuenta.
- **Cada recogida, pago y correo lleva una clave de idempotencia** derivada del caso. DBOS puede repetir el paso que estaba a medias cuando se cayó todo; con la clave, repetirlo no paga dos veces.
- **Por encima de 500 € hace falta un supervisor**, con otras credenciales, y no puede ser quien aprobó el caso.
- **Si el transportista falla, se reintenta** con espera creciente. Si sigue fallando, no se toca el dinero.
- **El agente nunca llama a la pasarela de pago.** Solo la llama este proceso, y solo después de la aprobación humana.

**Qué es simulado:** el transportista, la pasarela de pago y el correo son tablas de la propia base de datos (`app/devoluciones/proveedores.py`). Se comportan como una API seria en lo que importa aquí: aceptan claves de idempotencia y a veces fallan con un 503. No hay dinero ni recogidas de verdad.

**La prueba del peor momento:**

```bash
python scripts/demo_caida.py
```

El script aprueba una devolución y mata el proceso de golpe justo después de que la pasarela haya pagado y antes de que DBOS lo apunte. Luego arranca de nuevo. El proceso termina y hay **un solo pago**. Si se quita la clave de idempotencia, el mismo test da `assert 2 == 1`: dos pagos.

| Endpoint | Quién | Qué hace |
|---|---|---|
| `POST /api/incidencias/{id}/revision` con `{"aprobado": true, "devolucion": true}` | revisor | Aprueba y arranca la devolución (422 si el tipo no la admite o el pedido no existe; el caso sigue pendiente) |
| `POST /api/devoluciones/{id}/supervisor` con `{"aprobado": true}` | supervisor | Segunda aprobación por encima del umbral |
| `POST /api/devoluciones/{id}/recepcion` con `{"recibido": true}` | revisor | Simula el aviso del almacén: ha llegado (o no) la mercancía |
| `GET /api/devoluciones/{id}` | revisor | Estado, importe, recogida y pago |

Admiten devolución los tipos `daño` y `entrega_incorrecta` (con recogida) y `perdida` (sin recogida).

**Límites:** se devuelve el valor completo del pedido, sin devoluciones parciales. Las esperas largas (días al almacén) ocupan un hilo mientras el proceso está vivo, aunque sobreviven a los reinicios. Con muchas devoluciones a la vez haría falta usar colas de DBOS.

## Tests

`tests/test_devoluciones.py` (18 tests, sin claves). Cada test lleva en su docstring la pregunta que responde: camino feliz, importe sacado del pedido, reintentos del transportista, compensación si la mercancía no llega o el almacén no responde, doble aprobación, doble arranque y la caída justo después de pagar. Con `pytest -k devolucion -v` se ven uno a uno.
