# 34 — Duplicar equipos

«Duplicar…» en la ficha de Equipos crea un equipo parecido al seleccionado. Vale para equipos y para
entradas analógicas y digitales de planta, de uno en uno.

## Qué se copia

| Dato | ¿Se copia? | Motivo |
|---|---|---|
| Parámetros del equipo | Sí | Es lo que ahorra trabajo |
| ID | No: lo da el usuario | Es único en toda la planta; se propone el siguiente número libre |
| Nombre | Sí, editable | Si contiene el ID original, se cambia por el nuevo |
| Sensores del equipo | A elección, uno a uno | Con ID nuevo, midiendo el equipo nuevo |
| Curvas de sensores | Sí | Si el sensor que las dispara también se copia, usan su copia |
| Conexiones | No | Los puertos del original ya están ocupados |
| Mapping al PLC | No | Dos señales no pueden compartir dirección |
| Fallos y forzados de sensores | No | Son estado de prueba, no configuración |
| Tag ISA de un sensor digital | No | Identifica al instrumento original |
| Posición en la Vista SCADA | No | Se coloca con su propio tag |

Una entrada analógica de planta conserva su valor o curva simulados: es su valor propio, no un
forzado. Un motor duplicado sigue vigilando el mismo equipo en su protección por sobrepresión; se
cambia en Parámetros.

## API

`POST /api/v1/plant/duplicate` con `{source_id, id, name?, sensors?: [{source_id, id}]}` devuelve la
planta. Es todo o nada: si un ID está en uso (`409 id_exists`) o un sensor no es del equipo
(`422 sensor_not_in_source`), no se crea nada. La copia se hace en `app/domain/duplicate.py`; el
frontend solo propone los ID.
