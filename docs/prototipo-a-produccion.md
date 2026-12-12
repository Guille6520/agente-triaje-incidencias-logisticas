# Del notebook a producción

Este proyecto empezó como un notebook de Colab para probar una idea de arquitectura de seguridad, con ataques reales incluidos (prompt injection, fraude por valor inflado, autoridades inventadas...). Ese notebook sigue intacto en [`prototipo/`](../prototipo/), con su propio README explicando qué se probó y qué se rompió.

Esta segunda fase toma esa misma lógica de negocio (sin cambiarla) y la lleva a algo que se puede desplegar y usar de verdad:

| | Prototipo (`prototipo/`) | Producción (`app/`) |
|---|---|---|
| Entrada/salida | Celdas de notebook, a mano | API REST + demo web |
| Base de datos | SQLite en el propio Colab | PostgreSQL |
| Control humano | Solo enrutado (etiqueta, no bloqueo) | Bloqueo real con `interrupt()` de LangGraph: el grafo se pausa de verdad |
| Pruebas | 18 celdas manuales | pytest + CI en GitHub Actions |
| Configuración | API key en secretos de Colab | Variables de entorno (`.env`) |
| Despliegue | Ninguno | Docker Compose |
