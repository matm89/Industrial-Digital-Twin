# 31. Importador de equipos desde listado o P&ID

## Objetivo

Crear en bloque los equipos de la planta a partir de un listado de equipos o de un P&ID, en lugar
de darlos de alta uno a uno. Cada tag se asigna a un tipo de equipo de la app con **reglas**
editables por el usuario.

## Reglas tag → equipo

- El tag (`03-XV-101`, `XV101`, `U1-XV-102`, `HPS-01`) se divide en grupos de letras. Para cada
  grupo, en orden, se busca primero una regla **exacta** y luego una de **prefijo** (gana la más
  larga). El primer grupo con regla decide, así un área con letras delante (`U1-`) no estorba.
- Si ningún grupo tiene regla exacta o de prefijo, se prueban las reglas **contiene** sobre el tag
  entero en mayúsculas (gana el texto más largo). Su texto admite letras, números, `-` y `_`
  (hasta 20), p. ej. `H2` o `-HP-`; las exactas y de prefijo son solo letras (hasta 10).
- Destino: una **plantilla** (integrada o propia, con parámetros fijos como el fluido o el gas),
  una **entrada analógica de planta** (PT, TT…), una **entrada digital de planta** (genérica,
  pulsador, selector o seta) o **no importar**.
- Se guardan en `<data_dir>/import_rules.json` (`schema_version: 1`). Sin fichero se usan las de
  partida (`DEFAULT_RULES`). Al guardar, el backend comprueba que cada plantilla existe y que sus
  parámetros fijos producen un componente válido.

## Fuentes

| Fuente | Cómo se leen los tags |
|---|---|
| `.xlsx` / `.csv` / `.txt` | Cabecera Tag / Tag No. / Equipo / Item / Código… (+ Descripción / Servicio como nombre). Sin cabecera, la columna con más valores con forma de tag. En `.xlsx`, la hoja con cabecera reconocida (o la de más tags). |
| `.dxf` ASCII | TEXT, MTEXT (sin códigos de formato) y ATTRIB. Si un bloque tiene un atributo solo de letras y otro solo de número, se añade `LETRAS-NÚMERO`. |
| Texto pegado | Palabras en mayúsculas con letras y números (`03-XV-101`). Repetidos se funden. |
| `.pdf` vectorial | Desde v0.23.0: texto con coordenadas, burbujas ISA y confianza (doc 32). |
| PDF escaneado, imágenes | Solo con el lector opcional con IA (doc 32). |
| DWG | No se lee: guardarlo como DXF. |

Lo que no tiene regla aparece «Sin regla», desmarcado, con su código en la lista de códigos
desconocidos (un clic crea la regla).

**Decisión (revisada en v0.23.0, doc 32):** el PDF se lee con `pypdfium2`; no hay OCR local. Un
PDF escaneado o una imagen solo se leen con el lector opcional con IA.

## Vista previa y alta

- `POST /api/v1/plant/import/preview` (`{file: {name, content_base64}}` o `{text}`; ≤ 10 MB, ≤ 5000
  tags): no cambia nada. Estados: `new`, `exists` (ya hay un equipo, sensor o conexión con ese id),
  `duplicate`, `unknown`, `ignored`, `invalid` (tag que no sirve de id o regla con plantilla
  borrada). El id es el tag con lo no permitido cambiado por `-`.
- `POST /api/v1/plant/import/apply`: crea **todos o ninguno**; nunca borra ni modifica lo
  existente. Los equipos quedan sin conexiones (aviso «suelto», doc 27) con los parámetros de su
  plantilla; sus señales aparecen en el mapping sin mapear.
- `GET/PUT /api/v1/plant/import/rules`, `POST /api/v1/plant/import/rules/reset`.

## Límites y siguientes pasos

- No importa conexiones (líneas del P&ID) ni instrumentos asociados a su equipo.
- Opcional: generar el mapping por defecto de las señales de los equipos importados.
