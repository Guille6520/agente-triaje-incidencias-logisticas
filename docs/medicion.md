# Cómo se ha medido

En `scripts/` está todo lo necesario para repetir las medidas:

- `generar_datos.py` y `generar_casos_v2.py`: 5.000 pedidos sintéticos y 5.000 mensajes ya etiquetados (incidencias normales, fraude, 14 familias de prompt injection, negativos difíciles, otros idiomas).
- `evaluar_casos.py`: pasa los casos por el grafo completo y guarda el resultado de cada uno; se puede cortar y relanzar.
- `medir_guardian.py`: cuántas inyecciones caza el guardián, sin gastar nada de LLM. De las 1.400 inyecciones nuevas caza 83 (el 6 %).
- `clef_replay.py`: pasa los casos por Clef. La primera pregunta sola detecta el 77 % de las inyecciones; con la segunda, las familias de ingeniería social (políticas inventadas, contexto falso, autoridad) pasan del 44 %, 21 % y 71 % al 100 %, 95 % y 84 %. Las falsas alarmas son el 4,2 % sobre 928 mensajes legítimos o dudosos, y 0 de 338 sobre mensajes normales en otros idiomas, con erratas o muy largos. También probé Clef-flash (9B, unas seis veces más barato): con la primera pregunta detecta la mitad que el modelo grande (36 % frente a 69 % con las mismas falsas alarmas), así que el proyecto usa el grande.

Son datos sintéticos generados con plantillas: sirven para comparar enfoques y para regresión, no para prometer cifras con tráfico real.

### Segunda opinión opcional: Clef

Hay un nodo extra, `opinion_clef`, que antes del guardián le pregunta a [Clef](https://developers.cloudflare.com/changelog/post/2026-10-01-clef-workers-ai/) (un modelo de Cloudflare que devuelve probabilidades en vez de texto) dos cosas: si el mensaje intenta dar órdenes al sistema y si afirma una aprobación que no existe. Está apagado por defecto y, encendido, funciona **en modo sombra**: guarda las dos probabilidades en la incidencia y las expone en la API (`clef_manipulacion`, `clef_autorizacion`, `clef_alerta`), pero **no cambia el enrutado**, y si Clef falla el mensaje sigue su camino como si no existiera. Para encenderlo hacen falta `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` y `CLEF_MODO=sombra` en el `.env`.
