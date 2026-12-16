# 32. Lector de P&ID: PDF vectorial y lector opcional con IA

## Objetivo

Sacar los tags de equipos e instrumentos de un P&ID en PDF sin copiar el texto a mano, y
proponer para cada uno un tipo de equipo con una **confianza**, para que el usuario revise antes
de crear nada. Amplía el importador de equipos (doc 31): mismas reglas, misma vista previa y mismo
alta; solo cambia cómo se leen los tags.

## Lectores intercambiables

`app/plant_import/readers.py` define `TagReader` (`id`, `read(name, data) -> Extracted`). La
vista previa no sabe qué lector se usó.

| Lector | `reader` | Qué lee | Red |
|---|---|---|---|
| `FileReader` | `text` (por defecto) | `.xlsx`/`.csv`, DXF, **PDF vectorial**, texto pegado | No |
| `VisionReader` | `vision` | PDF (también escaneado) e imágenes PNG/JPEG/WebP/GIF | API de Anthropic |

Para añadir otro (DEXPI, OCR local…) basta con implementar `TagReader`.

## PDF vectorial (`pdf_reader.py`)

- `pypdfium2` (PDFium, Apache-2.0/BSD; rueda con binarios para Windows): trozos de texto con su
  rectángulo. **Decisión:** no PyMuPDF (licencia AGPL, incompatible con distribuir el ejecutable
  sin abrir el código) ni `pypdf` (no renderiza páginas, que hacen falta para la IA).
- Cada palabra con forma de tag (`is_tag`) entra con una confianza por su forma
  (`shape_confidence`): 0,95 patrón ISA (`03-XV-101`, `FT101`, `U1-PIC-201A`); 0,6 otra palabra
  con letras y números; 0,4 si parece número de línea o de plano (≥ 4 segmentos o un segmento
  de ≥ 7 cifras). Las palabras con `"` (números de línea `2"-W-1001-A1A`) no son tags.
- **Burbujas ISA**: letras (1-5) con un número justo debajo (entre 0,3 y 2,2 alturas de letra,
  centrados) se unen en `FT-101` con confianza 0,8.
- **Cajetín**: si el texto contiene DRAWING, DWG, REV, SHEET, HOJA, PLANO, FECHA… la confianza se
  reduce a la mitad.
- Un tag repetido en varias páginas queda una vez, con su mayor confianza y la primera página.
- Hasta 50 páginas. Un PDF **sin texto** devuelve `422 import_no_text` y la interfaz ofrece la IA.

## Confianza en la vista previa

`confidence = lectura del tag × encaje de la regla` (exacta 1, empieza por 0,9, contiene 0,8,
sin regla 0,5). Listados: 1 con cabecera reconocida, como mucho 0,8 sin ella. Las filas nuevas
con confianza < 0,5 salen **desmarcadas** («Confianza baja: revísalo»). La tabla muestra
alta (≥ 80 %), media (≥ 50 %) o baja, el filtro «Solo confianza baja» y, bajo el tag, la pista
del lector (burbuja unida, cajetín, símbolo visto por la IA) y la página si hay varias.

## Lector con IA (`vision.py`)

- **Opcional y desactivado por defecto.** Ajustes en `<data_dir>/vision_settings.json`
  (`enabled`, `model` = `claude-opus-5-5`, `effort` low/medium/high, `max_pages` 1-20 = 3,
  `grid` 1-3 = 2). La **API key de Anthropic** la pone el usuario y se guarda en el almacén de
  credenciales del sistema (keyring, servicio `IndustrialTwin Anthropic`); la API nunca la
  devuelve, solo `has_api_key`.
- Cada página se renderiza en escala de grises y se divide en `grid`×`grid` zonas de hasta
  1568 px con un 8 % de solape (PNG sin dependencias extra). Las imágenes sueltas se envían
  enteras (≤ 5 MB). Hasta 4 zonas en paralelo.
- Cada zona es una llamada a la Messages API con el SDK oficial `anthropic` (extra `ai`), salida
  estructurada (`output_config.format` JSON Schema: `tag`, `symbol`, `service`, `confidence`) y
  respaldo del servidor ante rechazos (`fallbacks: "default"`).
- La confianza de la IA se limita a 0,9: siempre se revisa. `symbol` pasa a la pista
  («IA: válvula de bola») y `service` al nombre. Se descartan los textos sin forma de tag.
- Errores claros: `vision_disabled`/`vision_no_key` (409), `vision_auth`, `vision_offline`,
  `vision_rate_limit`, `vision_refused`, `vision_bad_output` (502). El detalle de la vista
  previa indica zonas y tokens usados.
- La IA **solo propone**: el resultado pasa por las reglas y la vista previa; tras crear equipos
  leídos con IA no se vuelve a llamar a la API (se marcan como creados en la tabla).

## API

- `POST /api/v1/plant/import/preview` admite `reader: "text" | "vision"` (vision solo con
  fichero). Respuesta con `reader`, `low_confidence` y, por fila, `confidence`, `page`, `hint`.
- `GET/PUT /api/v1/plant/import/vision` (ajustes + estado: `has_api_key`, `pdf_available`,
  `sdk_available`, `key_store_error`).
- `PUT/DELETE /api/v1/plant/import/vision/api-key`.

## Seguridad y privacidad

- Con la IA, las imágenes del plano salen del equipo hacia `api.anthropic.com`. La interfaz lo
  avisa y no se llama a la API salvo con «Leer con IA».
- La API key no se escribe en ficheros, logs ni respuestas. Los cambios siguen protegidos por
  la cabecera anti-CSRF y Host loopback (doc 26).

## Límites y siguientes pasos

- Sin OCR local: un PDF escaneado sin IA no se lee.
- No se leen líneas ni conexiones del P&ID, ni símbolos sin tag.
- Posibles mejoras: lector DEXPI (XML), asociar instrumentos a su equipo por cercanía, plantilla
  de bomba para los tags `P-`.
