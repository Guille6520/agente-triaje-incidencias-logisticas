# Agente de triaje de incidencias logísticas

[![CI](https://github.com/Guille6520/agente-triaje-incidencias-logisticas/actions/workflows/ci.yml/badge.svg)](https://github.com/Guille6520/agente-triaje-incidencias-logisticas/actions/workflows/ci.yml) ![Python](https://img.shields.io/badge/python-3.11-blue) [![Licencia MIT](https://img.shields.io/badge/licencia-MIT-green)](LICENSE)

Un sistema que recibe mensajes de clientes con incidencias de envío, los clasifica, los contrasta con los datos reales del pedido y prepara una respuesta. Lo inofensivo se responde solo. Lo que tiene consecuencias va a una persona, y de verdad se queda esperando a que esa persona decida.

Está construido como un grafo de LangGraph con seis capas, sobre la idea de que **la seguridad está en la arquitectura, no en confiar en que el modelo acierte siempre**.

Gestioné incidencias de transporte a mano durante seis años como jefe de tráfico. Este proyecto automatiza ese trabajo, y el diseño sale de ahí más que de ningún curso.

## Cómo se ve

![Demostración: tres mensajes reales al sistema (daño sin foto, reclamación inflada e inyección de instrucciones) y el panel de revisión humana](docs/video/demo.gif)

*Grabación de la aplicación con Docker Compose y gpt-oss-120b vía Groq, con los pedidos de prueba que trae la base. El daño sin foto se resuelve solo con una plantilla; la reclamación de 3.000 € por un pedido declarado en 200 € se pausa hasta que una persona la aprueba; la inyección no consigue ningún reembolso. Vídeo en [docs/video/demo.mp4](docs/video/demo.mp4).*

El formulario para simular un mensaje entrante:

![Formulario para simular un mensaje de cliente](docs/capturas/formulario.webp)

Y el resultado de un caso que el sistema resuelve solo: un daño sin foto, al que contesta pidiéndola con una plantilla fija.

![Resultado de un caso auto-resuelto](docs/capturas/resultado.webp)

## El recorrido de un mensaje

```
guardian → clasificar → enriquecer → decidir → verificar → revisar_humano / auto_resuelto
 (reglas)    (LLM)      (base datos)  (reglas    (LLM juez)     ↑
                                       + LLM)                    │
                                                    aquí el grafo se PAUSA de verdad
                                                    hasta que alguien aprueba o rechaza
```

Las vías están dibujadas de antemano. El modelo trabaja dentro de los nodos, pero no elige el camino. La única salida que evita a un humano es `auto_resuelto`, y solo la alcanzan los casos 100% deterministas (plantillas fijas de Python, sin texto libre de un LLM de por medio).

### Las seis capas

1. **Guardián — sin LLM.** Reglas baratas que cazan lo evidente antes de gastar una llamada al modelo.
2. **Clasificar — con LLM.** Extrae tipo, urgencia, transportista y número de pedido con salida estructurada (`Literal` de Pydantic).
3. **Enriquecer — sin LLM.** Contrasta el mensaje con la base de datos real: si el pedido existe, si quien escribe es el titular, si lo que cuenta cuadra.
4. **Decidir — reglas + LLM.** Tres niveles: casos mecánicos que se auto-resuelven con plantillas fijas, reglas que escalan lo crítico, y el LLM solo para los casos grises de bajo riesgo.
5. **Verificar — con LLM.** El juez de salida: revisa que el borrador no prometa dinero, no filtre datos de otros pedidos, ni se salga del papel.
6. **Revisar humano.** Todo lo que no es 100% determinista se pausa aquí (`interrupt()`, persistido en Postgres) hasta que una persona lo aprueba o lo rechaza desde el panel.

## Después de aprobar: devoluciones (DBOS)

El revisor puede pulsar **«Aprobar y devolver el dinero»**. Entonces empieza un proceso duradero, guardado en el mismo PostgreSQL con [DBOS](https://github.com/dbos-inc/dbos-transact-py):

```
leer el pedido ─> [supervisor si pasa de 500 €] ─> pedir recogida ─> esperar al almacén ─> reembolsar ─> avisar al cliente
```

- **El importe sale del pedido en la base de datos**, nunca del mensaje ni del LLM.
- **Cada recogida, pago y correo lleva clave de idempotencia:** si el servidor muere a mitad, al arrancar retoma donde iba sin pagar dos veces. `python scripts/demo_caida.py` lo demuestra matando el proceso justo después de pagar.
- **Por encima de 500 € aprueba también un supervisor**, que no puede ser quien aprobó el caso.
- **Si la mercancía no llega o el transportista sigue caído, no se paga:** se cancela la recogida y el caso vuelve a una persona.

El transportista, la pasarela y el correo son simulados. Detalle, endpoints y límites en [docs/devoluciones.md](docs/devoluciones.md).

## Cómo ejecutarlo

```bash
cp .env.example .env
# edita .env y pon tu GROQ_API_KEY (gratis en console.groq.com)
docker compose up --build
```

- Formulario para simular un mensaje entrante: http://localhost:8000/
- Panel de revisión humana: http://localhost:8000/revision (usuario/contraseña de `.env`)
- Documentación interactiva de la API: http://localhost:8000/docs

## Más detalle

- [Cómo se ha medido](docs/medicion.md): 5.000 casos sintéticos etiquetados y segunda opinión con Clef.
- [Del notebook a producción](docs/prototipo-a-produccion.md).
- [Devoluciones con DBOS](docs/devoluciones.md): el proceso, sus reglas, los endpoints y la prueba de la caída.

## Cómo correr los tests

```bash
pip install -r requirements-dev.txt
pytest
```

Los tests de las capas deterministas (guardián, enriquecer, decidir) y el mecanismo de `interrupt()` no necesitan ninguna clave. Los 18 casos de seguridad del notebook original (`tests/test_seguridad.py`) sí necesitan una `GROQ_API_KEY` real — se saltan solos si no la tienen, tanto en local como en CI. Los 18 de devoluciones (`tests/test_devoluciones.py`) tampoco necesitan claves.

## Stack

- **LangGraph** para el grafo de estados, con **PostgreSQL** como backend del checkpointer (lo que hace posible el `interrupt()` real)
- **gpt-oss-120b vía Groq** como modelo — gratis, y coherente con la idea del proyecto: no le confío la seguridad al modelo, de eso se encargan las capas deterministas
- **FastAPI** para la API y el panel web (Jinja2)
- **SQLAlchemy + Alembic** para los datos de negocio (pedidos, incidencias) sobre PostgreSQL
- **pytest + GitHub Actions** para las pruebas, incluyendo regresión de seguridad
- **DBOS** para las devoluciones como proceso duradero, sobre el mismo PostgreSQL
- **Clef (Cloudflare Workers AI)**, opcional, como segunda opinión con probabilidades en modo sombra

## Limitaciones

- Los datos son de prueba: la app arranca con cuatro pedidos, uno preparado a propósito para el caso de fraude por valor inflado (igual que en el prototipo), y `scripts/generar_datos.py` carga 5.000 más. Ninguna cifra de esta página sale de tráfico real.
- No hay envío real de email/tickets: la "respuesta enviada" es el texto final que el sistema produce, no una integración con un proveedor de correo o un ticketing real. Añadirla es cuestión de un adaptador en `app/api/` o `app/web/`, no de tocar el grafo.
- El panel de revisión usa autenticación básica de un solo usuario; para varios revisores haría falta gestión de usuarios de verdad.

## Licencia

MIT, ver [LICENSE](LICENSE).
