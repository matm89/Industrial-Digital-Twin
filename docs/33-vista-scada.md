# 33. Vista SCADA del P&ID (sinóptico)

## Objetivo

Ver de un vistazo el estado de los equipos simulados sobre el propio P&ID: el plano queda de
fondo y cada equipo se dibuja en 2D encima de su tag, con un color según su estado, sus valores
simulados y la orden que le manda el PLC. Es una pantalla de **diagnóstico del gemelo**: no
sustituye a WinCC Unified ni da órdenes (las órdenes manuales siguen en Simulación).

## ¿Hace falta IA?

**No** con un PDF exportado del CAD. El texto del PDF ya trae la posición de cada tag (el mismo
lector de la doc 32), así que:

- el fondo se renderiza dos veces: con texto (modo Editar) y **sin objetos de texto** (modo
  Interactivo). Los objetos de texto se quitan del PDF en memoria con `pypdfium2`, también dentro
  de bloques (Form XObjects, típicos de AutoCAD); líneas y símbolos se conservan;
- cada equipo de la planta se coloca sobre su tag: ID del equipo = `tag_to_id(tag)`, sin
  distinguir mayúsculas y aceptando la forma sin guiones (`XV101` = `XV-101`). Si un tag sale
  varias veces se usa la de mayor confianza (burbujas ISA unidas; el cajetín baja) y, a igualdad,
  la de letra más grande.

La IA es **opcional** y solo para planos **escaneados o en imagen**, que no tienen texto:
«Ubicar con IA» manda la página en zonas (`grid`×`grid`) a Claude y pide el centro de los
equipos **sin colocar**; la posición en la zona se pasa a la página. Usa los mismos ajustes
(`vision_settings.json`) y la misma API key (keyring) que el lector de P&ID. Sin IA, esos
equipos se colocan a mano. En una imagen no se puede borrar el texto: el fondo se atenúa.

## Datos y persistencia

`<data_dir>/synoptic/`:

| Fichero | Contenido |
|---|---|
| `layout.json` | `SynopticLayout` (schema_version 1): plano, página, tamaño, `anchors` (tags con posición, `text` o `vision`), `placements` (posiciones puestas a mano, tamaño, oculto) y `symbol_scale` |
| `background.png/jpg…` | Fondo sin texto (o la imagen tal cual) |
| `background_text.png` | Fondo con texto (solo PDF vectorial) |
| `source.pdf/png…` | Plano original, para cambiar de página o ubicar con IA |

Posiciones en fracciones de la página vista (0..1, origen arriba a la izquierda, con la rotación
de la página aplicada): no dependen de la resolución del render (2400 px de lado mayor, gris).
Un plano nuevo (u otra página) descarta lo colocado a mano y conserva el tamaño de símbolos.

## API (`/api/v1/synoptic`)

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `` | Vista: `layout`, `items` (equipos con sitio: posición, tipo, `source` manual/text/vision), `unplaced`, `unknown_tags` |
| POST | `/drawing` | Carga el plano (`file` base64 ≤ 10 MB, `page`) |
| POST | `/page` | Otra página del mismo PDF |
| GET | `/background?text=false` | Imagen de fondo (`no-store`) |
| PUT / DELETE | `/placements/{id}` | Posición a mano (x, y, scale, hidden) / volver a la automática |
| PUT | `/settings` | `symbol_scale` |
| POST | `/locate` | Ubicar con IA (409 si está desactivada, sin key o sin plano) |
| DELETE | `` | Quita plano y posiciones |

Los cambios exigen la cabecera anti-CSRF y Host loopback (doc 26).

## Frontend (`pages/Scada.tsx`, `scada.ts`)

- Sondea `/simulation` y `/simulation/signals` cada 0,5 s, como Simulación.
- `scada.ts` traduce los valores del motor a un estado de dibujo **sin cálculos físicos**:
  válvula abierta ≥ 99 %, cerrada ≤ 1 %, si no «en movimiento»; motor/compresor igual con la
  velocidad, más `fault` (fallo) y `alarm`; depósito de agua: `lsh/lsl` alarma, `lshh/lsll`
  fallo, relleno nivel/altura; depósito de gas: `psh/psl` alarma, alivio abierto (p ≥ tarado)
  fallo, relleno p/máx. de trabajo; sensor analógico: calidad mala = magenta; digital activo =
  ámbar.
- Órdenes: las señales `command` del equipo; se muestra el valor que el gemelo **leyó del PLC**
  en el último paso (`stats.plc_commands`). Sin conexión o sin mapping: «sin orden del PLC».
- Valores en la unidad preferida del usuario (`units.ts`).
- **Buscador** en el panel lateral: filtra equipos (colocados, ocultos y sin colocar) y
  `free_tags` (tags del plano que no son equipos, con su posición). Centra y marca con zoom el
  elegido; un equipo sin colocar se coloca con un clic o sobre un texto parecido (mismo número).
- Arriba, el aviso «¿Hace falta IA?» con «Cómo configurar la IA» (pasos + `AiSettingsPanel`,
  compartido con el importador). Guía «ⓘ Cómo configurar» con los colores.

## Límites y siguientes pasos

- El símbolo se pone sobre el **texto** del tag, no sobre el dibujo del equipo: se ajusta
  arrastrando en Editar. Posible mejora: acercarlo al símbolo gráfico más próximo.
- No se colorean las tuberías (el motor da caudal por conexión en `process`; se podría pintar
  la línea si se leyeran las polilíneas del PDF).
- Solo lectura: no se mandan órdenes desde el sinóptico.
