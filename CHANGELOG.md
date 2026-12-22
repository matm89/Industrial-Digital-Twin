# Registro de cambios

Formato: [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). Versionado semántico.

## [0.25.0] - 2026-12-22

### Añadido
- **Duplicar equipos** («Duplicar…» en la ficha de Equipos): crea un equipo parecido con los mismos
  parámetros y un ID nuevo, propuesto y editable. Los sensores del equipo se pueden copiar a la vez,
  cada uno con su ID. Sirve también para entradas analógicas y digitales. No copia conexiones,
  mapping al PLC, posición en la Vista SCADA, fallos ni forzados. API `POST /api/v1/plant/duplicate`.
  Doc 34.
- **Eliminar equipos con la tecla Supr**: borra, con confirmación, los equipos seleccionados en la
  lista. Ctrl + clic y Mayús + clic seleccionan varios. Supr no actúa mientras se escribe en un
  campo ni con un diálogo abierto. Si alguno tiene conexiones o sensores, se eliminan los demás
  y se indica cuál no y por qué.
- **Entrada digital de planta** en Equipos: «+» → «Entrada digital» da de alta un bit con su propio
  estado, sin medir ningún equipo: **genérica** (tipo nuevo `DI`), pulsador, selector o seta de
  emergencia. Su ficha tiene Parámetros (estado inicial, contacto NA/NC), PLC, Simulación y Señales;
  en marcha se pone a 1 o a 0 en «Forzados y fallos de sensores». Doc 24.
- Importar equipos: las reglas y la vista previa admiten «Entrada digital de planta» como destino.
- API `POST /api/v1/plant/digital-inputs` (`{id, kind?, name?}`), `plant_input` en
  `/plant/digital-sensor-kinds`, acción `digital_input` en las reglas de importación.
- **Buscador en la Vista SCADA**: busca equipos por tag o nombre (también sin guiones). Un equipo
  colocado se centra y se marca en el plano con zoom; uno sin colocar pasa a Editar para
  colocarlo, con atajos para ponerlo sobre un texto parecido del plano (mismo número de lazo).
  Encuentra también los textos del plano que no son equipos. La API devuelve `free_tags`.

### Cambiado
- `asyncua` queda fijada por debajo de la 3 (`>=2.1,<3`): con la 3.0.0 fallan los tests de OPC UA.

## [0.24.0] - 2026-12-16

### Añadido
- **Vista SCADA del P&ID** (pestaña nueva «Vista SCADA»): el P&ID queda de fondo y encima se
  dibujan en 2D los equipos simulados (depósitos, válvulas, motores, compresores, sensores) con
  colores según su estado (abierta/en marcha, cerrada/parada, en movimiento, alarma, fallo,
  medida mala), sus valores simulados y, en azul, la **orden que les manda el PLC** (`PLC ▸
  open_cmd = 1`). Pulsando un equipo se ven todas sus variables y órdenes. Doc 33.
- **Sin IA para PDF del CAD**: el fondo se renderiza **sin los objetos de texto** del PDF
  (también dentro de bloques) y cada equipo se coloca solo encima de su tag (ID = tag; también
  sin guiones). Modo **Interactivo** (fondo atenuado y sin texto) y **Editar** (fondo con texto,
  arrastrar símbolos, colocar los que falten, tamaño, ocultar). Varias páginas, zoom y tamaño de
  símbolos. Todo se guarda en `<data_dir>/synoptic/`.
- **IA opcional** para planos escaneados o en imagen: «Ubicar con IA» pide a Claude la posición
  de los equipos sin colocar (mismos ajustes y API key que el lector de P&ID). En la parte
  superior de la pestaña, «Cómo configurar la IA» con los pasos y los ajustes.
- API `/api/v1/synoptic` (vista, `POST /drawing`, `POST /page`, `GET /background?text=`,
  `PUT/DELETE /placements/{id}`, `PUT /settings`, `POST /locate`, `DELETE`).

### Cambiado
- Los ajustes del lector con IA son un componente compartido (`AiSettings.tsx`) entre el
  importador de equipos y la vista SCADA; «Guardar ajustes» pasa dentro de la pestaña.

## [0.23.0] - 2026-12-08

### Añadido
- **Lector de P&ID en PDF** en «Importar equipos»: lee el texto del PDF vectorial con su posición
  (sin red ni copiar y pegar), detecta tags ISA (`03-XV-101`, `FT101`), une las burbujas de
  instrumento con letras y número en dos líneas (`FT` + `101` → `FT-101`), descarta números de
  línea y baja la confianza de los textos del cajetín. Nueva dependencia `pypdfium2`
  (Apache-2.0/BSD). Doc 32.
- **Confianza en la vista previa**: cada fila muestra confianza alta/media/baja (lectura del tag ×
  encaje de la regla), la pista del lector y la página. Las filas con confianza baja salen
  desmarcadas; nuevo filtro «Solo confianza baja».
- **Lector opcional con IA** para PDF escaneados e imágenes (botón «Leer con IA» y pestaña
  «Lector con IA»): **desactivado por defecto**, con la API key de Anthropic del usuario guardada
  en el almacén de credenciales del sistema. Divide cada página en zonas, usa Claude
  (`claude-opus-5-5` por defecto) con salida estructurada y propone tag, símbolo y servicio; la
  confianza de la IA se limita al 90 %. Extra opcional `ai` (`anthropic`), incluido en el
  ejecutable.
- Interfaz de lectores intercambiables (`TagReader`) para añadir otros formatos (DEXPI, OCR…).
- Guía «Cómo configurar» de Equipos: apartado **Lector P&ID con IA**; ayuda del importador
  actualizada (PDF, confianza).

### Cambiado
- Los PDF ya no piden copiar el texto: se leen directamente. Las imágenes y los PDF sin texto
  sugieren el lector con IA.

## [0.22.2] - 2026-12-08

### Añadido
- **Guías «ⓘ Cómo configurar» en todas las pestañas**, pensadas para usuarios nuevos, con el
  mismo diálogo por apartados que ya tenía Conexión PLC:
  - **Equipos**: crear equipos desde plantilla, parámetros, conexiones y estado, sensores y
    entradas analógicas, e importar equipos.
  - **Mapping PLC**: mapear señales, campos del mapping (escalado, 4-20 mA, escritura
    autorizada…), Explorador OPC UA y Explorador S7. Abre por el apartado de la subpestaña
    activa.
  - **Simulación**: controles (cargar, iniciar, paso, periodo, velocidad), órdenes y señales
    (estados de «Al PLC») y forzados y fallos de sensores.
  - Apartado común **Primeros pasos** con el orden de configuración Equipos → Mapping PLC →
    Conexión PLC → Simulación, también en la ayuda de Conexión PLC.

## [0.22.1] - 2026-12-07

### Añadido
- **Importar equipos: coincidencia «Contiene»** en las reglas tag → equipo: la regla se aplica
  si el tag contiene el texto en cualquier parte (letras, números, `-`, `_`; p. ej. `H2`, `-HP-`).
  Se prueba después de las exactas y de «empieza por»; gana el texto más largo. Doc 31.

### Cambiado
- **Explorador OPC UA y Explorador S7 pasan a ser subpestañas de Mapping PLC** (Señales ·
  Explorador OPC UA · Explorador S7), ya que los dos sirven para rellenar el mapping. La barra
  superior queda en Equipos · Mapping PLC · Conexión PLC · Simulación. Los enlaces antiguos
  (`#/opcua`, `#/s7`) siguen funcionando y la ayuda indica la nueva ubicación.

## [0.22.0] - 2026-12-07

### Añadido
- **Importar equipos desde un listado o un P&ID**: botón «Importar…» en la lista de equipos.
  Lee listados de equipos y listas exportadas de herramientas P&ID (`.xlsx`/`.csv`; columna del
  tag por su cabecera o, si no la hay, la que tenga más tags), planos DXF ASCII (textos y
  atributos de bloque; letras y número en atributos distintos se unen) y texto pegado (p. ej.
  copiado de un PDF). Vista previa con el tipo detectado, los que ya existen, repetidos y sin
  regla; se puede cambiar nombre y tipo por fila. Crea todos o ninguno, sin tocar los existentes,
  sin conectar. **Reglas tag → equipo** editables en la app (código exacto o «empieza por»,
  plantilla o entrada analógica o «no importar», fluido/gas fijo), guardadas en
  `import_rules.json`; de partida XV/SV/HV → válvula on/off, FCV/PCV/LCV/TCV/CV → proporcional,
  HPS/HP → depósito de gas, TK → depósito de agua, M → motor, K → compresor. Ayuda en la pestaña
  «Ayuda» del diálogo. API `/api/v1/plant/import/{rules,rules/reset,preview,apply}`. Doc 31.

### Cambiado
- La lectura de `.xlsx`/`.csv` pasa a `app/tabular.py`, compartida con el Explorador S7.

## [0.21.0] - 2026-12-07

### Añadido
- **Simulación dice si cada señal llega al PLC**: columna «Al PLC» en «Señales hacia el PLC» con
  el estado de la última escritura (escrita, vetada, no autorizada, medida mala, error, sin
  enlace; el motivo en el texto emergente) y avisos visibles si la escritura está vetada o el
  PLC/servidor la rechaza. Antes un rechazo del servidor (nodo de solo lectura, tipo distinto…)
  no se veía en ningún sitio. API: `GET /api/v1/simulation` → `stats.plc_writes`.
- **Explorador S7**: pestaña nueva para mapear S7comm como el Explorador OPC UA. Como S7comm no
  puede leer los nombres de las variables del PLC, se importan de TIA Portal: fuente de las DB y
  tipos (`.db`/`.udt`/`.scl`, «Generar fuente a partir de bloques») y tablas de variables
  (`.xlsx`/`.csv`). Los offsets de las DB se calculan con las reglas de acceso estándar; las DB
  optimizadas se marcan (S7comm no las lee). Se indica el número de cada DB, se elige una variable
  y se enlaza con una señal (área, DB, byte, bit y tipo). «Comprobar mapping» cruza cada señal S7
  con lo importado (variable en esa dirección, tipo, DB optimizada) y, si hay conexión S7
  configurada, lee la dirección del PLC y explica los errores (DB inexistente, fuera de rango,
  PUT/GET). Ayuda en «ⓘ Cómo configurar» → «Explorador S7». Doc 30.

## [0.20.4] - 2026-12-07

### Añadido
- **Simulación muestra las órdenes que llegan del PLC**: columna «Del PLC» en «Órdenes (PLC →
  gemelo)» con el valor leído en el último paso (manda sobre la entrada manual). Antes solo se
  veía lo pulsado a mano, así que un cambio hecho en el PLC/servidor OPC UA no se notaba en la
  tabla. La API lo da en `GET /api/v1/simulation` → `stats.plc_commands`.
- Avisos en esa tarjeta: sin conexión con el PLC; conectado pero con la simulación parada (las
  órdenes solo se leen al calcular un paso: hay que pulsar «Iniciar»); y mapping cambiado con la
  conexión abierta (hay que reconectar).

## [0.20.1] - 2026-12-07

### Corregido
- **Enlazar en el Explorador OPC UA** (y guardar una señal en «Mapping PLC») fallaba con «El
  mapping tiene errores» si **otra** señal seguía con un NodeId inválido, así que no se podían
  corregir de una en una. Ahora, al guardar una señal, solo bloquean sus propios errores y los
  errores nuevos; los que ya tenían otras señales se conservan y siguen marcados. Conectar sigue
  exigiendo el mapping entero sin errores.

## [0.20.0] - 2026-12-07

### Añadido
- **OPC UA con certificados** (cierra SEC-005): en «Conexión PLC → OPC UA → Seguridad OPC UA» se
  elige la **política** (`Basic256Sha256`, `Aes128_Sha256_RsaOaep`, `Aes256_Sha256_RsaPss`; y
  `Basic256`/`Basic128Rsa15`, obsoletas) y el **modo** (Firmar / Firmar y cifrar). «Consultar
  servidor» lista los endpoints que ofrece el servidor con su certificado y «Usar» los aplica.
- **Certificado de cliente** desde la app: generar uno autofirmado (URI de aplicación y equipos
  editables, RSA 2048–4096), importar certificado + clave (PEM o DER, clave cifrada o no) y
  descargarlo en `.der`/`.pem` para confiarlo en el servidor. La clave privada se guarda cifrada en
  la carpeta de datos con una contraseña aleatoria que vive en el Administrador de credenciales; la
  API nunca la devuelve.
- **Certificados de servidor confiados**: ver sujeto, validez y huellas SHA-256/SHA-1 y confiarlo;
  con seguridad solo se conecta a un servidor confiado. El Explorador OPC UA usa la misma
  configuración. API nueva bajo `/api/v1/plc/opcua/` (`endpoints`, `client-certificate`,
  `trusted`). Ver `docs/29-seguridad-opcua-certificados.md`.
- Guía «ⓘ Cómo configurar»: pestaña nueva «OPC UA con certificados» (app y TIA Portal). El botón
  pasa al pie del formulario de configuración, junto a «Descartar» y «Guardar».

### Cambiado
- `plc.json`: `opcua.security_policy` y `opcua.security_mode` (por defecto `None`; los ficheros
  anteriores cargan igual). Con política None y usuario, la pantalla avisa de que la contraseña
  viaja sin cifrar.

## [0.19.0] - 2026-12-07

### Añadido
- **Explorador OPC UA** (pestaña nueva): navega el servidor OPC UA configurado en «Conexión PLC»
  (solo lectura, con sesión propia: no hace falta estar conectado ni tener el mapping sin
  errores), muestra clase, tipo y valor de cada variable y permite **enlazar a mano** un nodo con
  una señal (NodeId `ns=` o `nsu=`; el tipo de PLC se propone según el tipo del nodo y se conserva
  el resto del mapping). «Comprobar mapping» revisa cada NodeId del mapping contra el servidor:
  formato, que exista, que sea variable y que su tipo encaje. API: `GET /api/v1/plc/opcua/browse`
  y `GET /api/v1/plc/opcua/check`. Ver `docs/28-explorador-opcua.md`.

### Corregido
- Un NodeId sin espacio de nombres ni tipo (p. ej. `03_XV_101_open` en lugar de
  `ns=3;s=03_XV_101_open`) dejaba todo el transporte OPC UA «sin enlace» con
  `Error parsing string ...`. Ahora el mapping no se puede guardar con un NodeId mal formado
  (error `invalid_node_id` con el formato correcto como ejemplo), la pantalla de mapping avisa
  mientras se escribe y, si llega uno al enlace, solo falla esa señal.

## [0.18.0] - 2026-12-07

### Añadido
- **Contraseña OPC UA desde la app**: en «Conexión PLC», campo *Contraseña* con «Guardar
  contraseña» y «Borrar». Se guarda cifrada en el almacén de credenciales del sistema (en Windows,
  el Administrador de credenciales; dependencia nueva `keyring`), **una por servidor y usuario**
  (`usuario@url`): al cambiar la URL o el usuario se usa la de ese servidor. La API solo dice si
  hay una guardada (`GET/PUT/DELETE /api/v1/plc/credentials/opcua`); nunca la devuelve ni la
  escribe en `plc.json`. `ITWIN_CREDENTIAL_STORE=memory` la guarda solo en memoria (equipos sin
  almacén del sistema).
- **Ayuda «ⓘ Cómo configurar»** en «Conexión PLC»: guía con pestañas (Pasos, S7comm, OPC UA,
  PLCSIM Advanced, Tiempos y fallos) que explica qué rellenar en cada transporte, qué preparar en
  TIA Portal y qué significa cada estado o error del enlace.

### Seguridad
- `password_env` ya no puede leer cualquier variable de entorno (auditoría SEC-003): solo nombres
  `ITWIN_OPCUA_*`. Antes, quien pudiera cambiar la configuración podía enviar p. ej. un token del
  equipo a un servidor OPC UA arbitrario. La contraseña guardada en el almacén tiene prioridad.
  Un `plc.json` antiguo con otro nombre sigue cargando, pero al conectar pide guardar la contraseña.
- Con usuario y sin contraseña guardada ni variable, conectar da `missing_credentials` con
  instrucciones (antes se enviaba una contraseña vacía).
- **API local protegida frente a webs ajenas** (auditoría SEC-001, SEC-011; doc 26): solo se aceptan
  hosts loopback (DNS rebinding), los cambios exigen la cabecera `X-Industrial-Twin: 1` y un `Origin`
  propio (CSRF), y se envían CSP y cabeceras anti-*iframe*. Scripts propios que usen la API deben
  añadir esa cabecera.
- Escuchar en la red (`--host 0.0.0.0`) avisa en el log de que la API queda sin autenticación
  (SEC-007); acepta cualquier host salvo que se fije `ITWIN_ALLOWED_HOSTS`.
- `plcsim.api_dll` solo admite una ruta local y absoluta a la DLL de Siemens, nunca de red
  (SEC-002: una DLL ajena ejecutaría código en el proceso).
- El ejecutable ya no lee `.env` de la carpeta actual (SEC-008).
- Vite 5.4.11 → 5.4.21 (SEC-010, solo servidor de desarrollo).
- Tests: 683 → 728.

### Cambiado
- **Equipos sueltos**: un componente sin conexiones ya no impide simular. `orphan_component` pasa
  de error a aviso y el motor simula el equipo aislado: un depósito mantiene su nivel o presión
  con sus interruptores y sensores; una válvula hace su carrera con finales de carrera y caudal 0;
  un compresor arranca y para con sus rampas y `run_fb`, sin bombear ni disparos/alarmas por
  presión (no hay presiones que vigilar). Un elemento conectado a medias sigue siendo un error de
  topología. Ver `docs/27-equipos-sueltos.md`.

### Pendiente
- Probar `plcsim` contra PLCSIM Advanced real (la parte .NET no tiene pruebas automáticas).
- **Prueba de laboratorio** (OpenPLC Runtime v4 en Docker, pasarela OPC UA, y S7-1500 real):
  pendiente; falta incorporar `infra/` del laboratorio al repositorio. Documentada en doc 22.
- Probar contra OpenPLC y un S7-1500 real; OPC UA con certificados y suscripciones.
- Sensores de operador/conexión y sensores sin equipo desde la UI (los forzados ya están); importador de P&ID (derivaciones en T).

## [0.17.2] - 2026-12-04

### Corregido
- **Frontend en blanco (404) tras la autoactualización**: el ejecutable relanzado heredaba
  `ITWIN_STATIC_DIR` del proceso anterior, que apunta a la carpeta temporal de PyInstaller de ese
  proceso (`_MEIxxxx`), borrada al salir. El backend arrancaba pero `GET /` devolvía 404. Ahora el
  proceso nuevo no hereda los valores por defecto del lanzador (frontend y datos) y calcula los
  suyos; las variables `ITWIN_*` que defina el usuario se siguen respetando. Este era el «error al
  lanzar la nueva versión» que obligaba a abrirla a mano.
- Aviso en el log si no se encuentra el frontend compilado.
- Tests: 681 → 683.

## [0.17.1] - 2026-12-04

### Corregido
- **Relanzamiento tras la autoactualización (Windows)**: el `.exe` recién descargado podía estar
  bloqueado unos segundos por el antivirus y el lanzamiento de la versión nueva fallaba, obligando
  a abrirlo a mano. Ahora se reintenta hasta 5 veces con espera creciente, se comprueba que el
  proceso nuevo sigue vivo a los 3 s y se abre en su propia consola. Si aun así no arranca, se sigue
  con la versión actual (la nueva se usa en el siguiente arranque) en lugar de terminar con error.

### Añadido
- **Cerrar el navegador cierra la aplicación**: cada pestaña se anuncia al cargar y se despide al
  cerrarse (`navigator.sendBeacon`); sin pestañas durante 10 s el ejecutable se apaga de forma
  ordenada (para la simulación y el enlace PLC). Una recarga no lo cierra. `--keep-running` o
  `ITWIN_EXIT_ON_CLOSE=false` lo desactivan; `ITWIN_CLOSE_GRACE_S` cambia el margen.
- API: `GET /api/v1/session`, `POST /api/v1/session/clients/{id}` y `.../{id}/close`.
- Tests: 669 → 681.

## [0.17.0] - 2026-12-03

### Cambiado
- Alta de una entrada analógica igual que la de los demás componentes: plantilla «Entrada
  analógica» → ID, Tipo y Nombre. Se crea con la escala inicial del tipo y un valor simulado, y
  los parámetros se ajustan después en su ficha, según el tipo elegido.
- Nuevo `POST /api/v1/plant/analog-inputs` (`{id, kind, name?}`); `KindInfo.default_range`;
  `GET /plant/sensor-kinds` añade `plant_input` y `default_range`.
- Plantilla con el nombre «Entrada analógica», sin más texto.
- Tests: 657 → 669.

### Eliminado
- El campo `tag` de los sensores analógicos (el ID hace de tag de instrumento), también en la vista
  de forzados.
- El diálogo de alta en dos pasos de la entrada analógica y su botón «Eliminar» dentro del
  diálogo de edición; se borra desde la ficha, que también quita su mapping.

## [0.16.0] - 2026-12-03

### Cambiado
- Una **entrada analógica de planta ya no mide un equipo**: es un componente en sí, con su propio
  valor de proceso simulado (`mode` `simulated` o `curve`, sin `target`). El PLC la lee para su
  lógica. Se crea con «+» → «Entrada analógica» dando directamente sus parámetros, y su señal sale
  en Mapping PLC.
- La lista de Equipos muestra solo esas entradas de planta. Los sensores que miden un equipo vuelven
  a gestionarse en la pestaña Sensores de ese equipo, y su crudo y fallos se editan en Mapping PLC.
- Cualquier tipo de transmisor salvo `UT` puede ir sin `target`. Sin `target`, `mode=process` se
  rechaza, también al forzar en caliente, y no se avisa de `sensor_simulated` ni `sensor_curve`.
- Tests: 653 → 657.

## [0.15.0] - 2026-12-03

### Añadido
- **Entradas analógicas en la lista de Equipos**, con el tipo «Entrada analógica». Se crean con
  «+» → «Entrada analógica»: primero el equipo que miden y después el transmisor, la señal y la
  escala. Su ficha tiene las pestañas Parámetros, PLC, Simulación y Señales. Siguen apareciendo en
  la pestaña Sensores del equipo medido, con un enlace a su ficha.
- `SignalMapping.analog_input`: crudo de la escala y valores de hilo roto y cortocircuito **de cada
  entrada**. Se editan en Equipos → entrada → PLC; el botón «Valores típicos S7-1500» los rellena
  solo si se pulsa. La escala SI se toma siempre de la entrada.

### Cambiado
- Mapping PLC muestra el crudo y los fallos de una entrada analógica, pero no los edita; allí se
  edita la dirección.
- Al borrar una entrada analógica desde Equipos también se quita su mapping.
- Validación: `analog_input_needs_sensor` (antes `profile_needs_analog_sensor`).
- Tests: 628 → 653.

### Eliminado
- Perfiles de entrada analógica compartidos (v0.13.0): `MappingSet.analog_profiles`,
  `SignalMapping.analog_profile`, la API `/mapping/analog-profiles` y su tabla en Mapping PLC.

## [0.14.0] - 2026-12-03

### Añadido
- **Transporte `plcsim`** (S7-PLCSIM Advanced, etapa 1 de doc 25): adaptador `PlcSimTags` que lee y
  escribe variables del PLC virtual por nombre simbólico con la API de Runtime de Siemens
  (`pythonnet`, solo Windows; la DLL se carga desde la instalación y no se distribuye). Mismo
  contrato que OPC UA: reconexión con espera, escritura vetada por defecto y errores por señal o
  por transporte. Campo `symbol` en el mapping, sección `plcsim` en la configuración del PLC,
  `python -m app.plc.probe plcsim`, extra `[plcsim]` y opción en las páginas Mapping y PLC.

### Documentación
- README, `docs/03`, `05`, `07`, `08`, `09`, `10` y los README de backend y frontend puestos al día
  con el estado v0.10.1: API real, estado por fase del roadmap y próximos pasos, ids tipo tag,
  adaptadores PLC y pruebas.

## [0.13.0] - 2026-12-03

### Añadido
- **Tipo de señal analógica** `signal` en todos los sensores analógicos: `4-20mA` (por defecto) o
  `0-10V`. La lectura incluye `electrical` y `electrical_unit` (mA o V, proporcional a la escala).
  - 4-20 mA: la rotura da 0 mA y el cortocircuito 24 mA; la lectura es mala y el mapping escribe su
    valor de fallo.
  - 0-10 V: rotura y cortocircuito dan 0 V; el PLC lee `range_min` como valor **bueno**
    (diagnóstico `line_open_undetected` / `line_short_undetected`).
- **Perfiles de entrada analógica** en el mapping (`analog_profiles`): tipo PLC, crudo de la escala y
  valores de hilo roto y cortocircuito, configurables por PLC (S7, OPC UA). Una señal con
  `analog_profile` escala la escala del sensor ↔ el crudo del perfil y, con fallo de línea, escribe
  el valor del perfil; su `bad_raw` propio manda. Un mapping nuevo trae el perfil «S7-1500 entrada
  analógica» (0…27648, fallo 32767) como ejemplo editable. API
  `PUT/DELETE /api/v1/mapping/analog-profiles/{id}` (409 `profile_in_use`).
- **Flujostatos** `FSH`/`FSL` en válvulas y conexiones: caudal volumétrico con agua (m³/s) y másico
  con gas (kg/s).
- **Presostatos** `PSH`/`PSL` también en depósitos de agua.
- **Avería de bloqueo** de los sensores digitales `fault`: `stuck_inactive` (llega la condición y no
  conmuta) y `stuck_active` (se queda disparado). Cadena: proceso → avería → forzado → contacto NA/NC
  → línea. La lectura lleva `process_condition` (condición real) y `fault`; aviso
  `digital_fault_active`; forzado en caliente por `PUT /simulation/forcings/digital/{id}`.
- FE: selector de señal y de avería en el diálogo de sensor (umbral de flujostato con selector de
  unidad), lecturas en mA/V y «proceso → bit PLC» en Simulación, avería en Forzados, perfiles en
  Mapping PLC (lista, alta, edición y borrado) y selector de perfil en el editor de mapping.
- Doc `docs/24-tipo-de-senal-y-averias-digitales.md`.

### Cambiado
- Las señales de sensores analógicos (`GET /plant/signals`) incluyen `range_min`, `range_max` y
  `electrical_signal`.
- `MappingBridge.write_feedback(values, line_faults)` y `StepResult.line_faults`.
- Una conexión con sensores digitales no se puede borrar (409 `connection_in_use`).
- `PUT /mapping/signals/{id}` valida el mapping completo (perfil inexistente → 422 `mapping_invalid`).
- Tests: 576 → 628.

## [0.12.0] - 2026-12-03

### Añadido
- **Ejecutables** de un solo fichero para Windows (`IndustrialTwin-windows-x64.exe`) y Linux
  (`IndustrialTwin-linux-x64`) con backend, frontend y adaptadores S7comm/OPC UA (PyInstaller,
  `packaging/IndustrialTwin.spec`, lanzador `app/desktop.py`). Abren el navegador y guardan los datos
  en la carpeta del usuario. Se usa el navegador del sistema en lugar de pywebview.
- **Autoactualización** al arrancar desde la última Release de GitHub, con verificación SHA-256;
  sin red o con la suma incorrecta sigue con la versión actual (`--no-update`,
  `ITWIN_AUTO_UPDATE=false`). Nunca interrumpe una simulación en marcha.
- **Workflow de Release** (`.github/workflows/release.yml`): con una etiqueta `vX.Y.Z` comprueba
  versiones, pasa ruff/mypy/pytest y el build del FE, compila en Windows y Linux y publica la Release.
- `GET /api/v1/version`: versión del backend y última Release de GitHub (consulta en segundo plano,
  caché de 1 h; `ITWIN_UPDATE_CHECK=false` la desactiva).
- Frontend: la cabecera muestra **BE v · FE v · GitHub v** junto a «Backend conectado», avisa si BE y
  FE no coinciden y enlaza a la Release nueva.
- Doc `docs/23-empaquetado-y-actualizacion.md`.

### Cambiado
- Versión única: `backend/app/__init__.py` (lo lee `pyproject.toml`) y `frontend/package.json`
  (lo inyecta Vite); un test exige que coincidan. El backend pasa de 0.1.0 a 0.12.0.
- Tests: 553 → 576.

## [0.11.5] - 2026-12-02

### Cambiado
- Frontend: el campo `kind` de los formularios de sensor se muestra como **Tipo**
  (`fieldLabel` en `labels.ts`; la interfaz sigue solo en español, sin i18n por ahora).

## [0.11.4] - 2026-12-02

### Cambiado
- Frontend: el desplegable `kind` de los sensores y la tabla de sensores muestran nombres en lugar
  de siglas ("Presión", "Presostato de alta", "Caudal másico (gases)"…); la sigla ISA queda en el
  tooltip de la tabla. El valor enviado al BE no cambia.

## [0.11.3] - 2026-12-02

### Cambiado
- Lista de plantillas simplificada a 6 genéricas: **Válvula on/off, Válvula proporcional, Motor,
  Compresor, Depósito de agua, Depósito de gas**. Desaparecen "Motor velocidad fija/con variador"
  (ahora `variable_speed` es un parámetro) y "Compresor H2/aire" (el gas se elige al añadirlo).
- Tests: 555 → 553.

## [0.11.2] - 2026-12-02

### Eliminado
- Alias de compatibilidad `modulating` → `proportional`: la app no está desplegada y no hay plantas
  guardadas, así que no se arrastra código legacy. `actuation` solo admite `on_off` y `proportional`.
- Tests: 556 → 555.

## [0.11.1] - 2026-12-02

### Cambiado
- Depósitos: ya no hay plantillas con volumen o gas en el nombre. Quedan **Depósito de agua** y
  **Depósito de gas**; el gas (aire/H2) y el volumen se eligen al añadirlo (con selector de unidad) y
  todo se puede editar después. Los depósitos ya creados no cambian.
- Tests: 557 → 556 (plantillas de depósito 3 → 2).

## [0.11.0] - 2026-12-02

### Cambiado
- `actuation` de las válvulas: `modulating` → **`proportional`** (el alias de compatibilidad se
  retiró en 0.11.2).
- **Unidades en el FE**: todos los parámetros numéricos con magnitud (equipos y sensores, forzados y
  comandos de simulación) tienen selector de unidad; el FE convierte a SI antes de hablar con el BE
  (doc 21). Nuevos `units.ts` y `UnitInput.tsx`.
- Tests: 556 → 557 (alias `modulating`).

## [0.10.2] - 2026-12-02

### Cambiado
- Válvulas: solo dos plantillas, **Válvula on/off** y **Válvula proporcional** (valor de API
  `actuation=modulating`). El **fluido** ya no va en la plantilla: es un parámetro que se elige al
  añadir la válvula (obligatorio) y se puede editar después.
- Formularios de parámetros: los booleanos (p. ej. `has_rearm`, rearme del compresor) son
  desplegables con etiquetas legibles, igual que los enumerados; nuevo `frontend/src/labels.ts` separa
  etiqueta visible y valor de API.
- Tests: 558 → 556 (plantillas de válvula 4 → 2).

## [0.10.1] - 2026-12-02

### Cambiado
- Los ids de equipos, sensores y puertos admiten tags de planta como `03-XV-101`: letras
  (mayúsculas y minúsculas), números, `-` y `_`, empiezan por letra o número y llegan a 64
  caracteres (antes: minúscula inicial, solo `a-z0-9_`, máximo 40). El punto sigue reservado como
  separador de `id.puerto` y de `id.señal`. Los ids existentes siguen siendo válidos.
- Pista del diálogo de alta de equipos actualizada.
- 18 tests nuevos (540 → 558), incluida una planta completa con ids tipo tag por API, simulación y
  forzados.

## [0.10.0] - 2026-12-02

### Añadido
- Forzados y fallos de sensores en caliente: `GET /simulation/forcings`,
  `PUT /simulation/forcings/analog/{id}` (valor forzado, fallo de transmisor congelado, fallo de
  línea abierta/cortocircuito/intermitente), `PUT /simulation/forcings/digital/{id}` (condición
  forzada, fallo de línea) y `POST /simulation/forcings/clear`. Cambian solo el estado vivo del
  motor: no modifican la planta guardada ni el mapping, y `reset` o una nueva carga los descartan.
  Los endpoints son `async` para aplicarse en el bucle del simulador, nunca a mitad de un paso.
- Pantalla Simulación: panel «Forzados y fallos de sensores» con lectura actual, forzar/soltar valor,
  fallos de transmisor y de línea, forzado de sensores digitales, contador de alteraciones activas
  y «Quitar todos». Lo que ya viene forzado en la planta guardada no cuenta como alteración.
- 8 tests nuevos (532 → 540).

## [0.9.0] - 2026-12-02

### Añadido
- OPC UA: NodeId por URI de espacio de nombres (`nsu=<uri>;s=…`), resuelto por el adaptador
  (asyncua no lo resuelve en `get_node`). Errores de URI por señal, no de enlace.
- Sondeo de solo lectura `python -m app.plc.probe` (S7 y OPC UA) para validar el enlace con un PLC
  antes de conectar el gemelo; nunca escribe.
- 16 tests nuevos (516 → 532).

## [0.8.0] - 2026-12-02

### Añadido
- Pantalla «Conexión PLC» (`#/plc`): configuración S7comm/OPC UA, conectar y desconectar, estado
  por transporte, habilitar/vetar la escritura con confirmación, y avisos (mapping cambiado,
  primera conexión fallida). La pantalla Simulación avisa de la pérdida de comunicación.
- Backend sin cambios.

## [0.7.0] - 2026-12-02

### Añadido
- Adaptador S7comm real (`S7Memory`, python-snap7) para marcas y DB, y adaptador OPC UA real
  (`OpcUaNodes`, asyncua) por NodeId. Librerías opcionales: extras `[s7]` y `[opcua]`.
- Puente multi-transporte: cada señal va por su transporte; un fallo de enlace corta ese
  transporte en la pasada (sin un timeout por señal) y los errores de señal no afectan al resto.
- `PlcLink`: sondeo del PLC en su propio hilo; el runner no espera a la red. Lecturas caducadas
  (`stale_after_s`) cuentan como pérdida de comunicación.
- Política `on_comm_loss` (`hold` o `safe_state`) y eventos `plc_comm_lost`/`plc_comm_restored`.
- API `/api/v1/plc`: configuración persistida (`plc.json`, sin secretos), conectar/desconectar,
  estado y permiso de escritura de sesión (no persistente, vetado en cada conexión).
- Reconexión con espera (`reconnect_s`) y cuatro barreras de escritura (mapping, sesión, puente,
  adaptador).
- Doc 22 y 54 tests nuevos (de punta a punta con servidores S7 y OPC UA reales).

### Cambiado
- `MappingBridge` acepta `nodes=` además de `memory=`; el runner acepta cualquier `PlcPort`.

## [0.6.0] - 2026-12-02

### Añadido
- Edición de parámetros de componentes desde el FE y alta, edición y borrado de sensores
  (analógicos y digitales), con formularios generados desde el OpenAPI del backend.
- `GET /plant/process-variables` (variables que publica cada tipo de equipo).

### Corregido
- La cabecera de Equipos mostraba «—» como fluido de las válvulas.

## [0.5.0] - 2026-12-02

### Añadido
- Editor visual del mapping en el FE: transporte, tipo, dirección M/DB, escalado, inversión,
  `bad_raw`, acceso de escritura y activación; errores del servidor visibles.
- Alta y borrado de conexiones desde la pestaña Conexiones.
- Backend sin cambios.

## [0.4.0] - 2026-12-02

### Añadido
- Frontend ligero (React 18 + TypeScript + Vite, sin librerías de UI; 52 KB gzip) con el estilo
  MES de referencia: pantallas Equipos (maestro–detalle, alta desde plantilla, borrado), Mapping
  PLC (lectura) y Simulación (control, órdenes manuales, señales, eventos).
- FastAPI sirve `frontend/dist` en `/` sin tapar la API (`ITWIN_STATIC_DIR`).
- Docs 21 y `frontend/README.md`.

## [0.3.0] - 2026-12-02

### Añadido
- Runner en tiempo real (`SimulationRunner`): bucle con cadencia y factor de velocidad, descarte
  de atrasos, pausa/reanudación, paso manual, entradas manuales validadas, eventos recientes y
  enganche opcional del puente con el PLC (las órdenes del PLC mandan sobre las manuales).
- API `/api/v1/simulation`: load, start, pause, resume, reset, step, config, inputs, signals,
  events y snapshot. Apagado limpio del bucle.
- Doc 20.

## [0.2.0] - 2026-12-02

### Añadido
- Mapping de señales gemelo ↔ PLC (S7 marcas/DB y OPC UA): tipos, escalado lineal SI ↔ crudo,
  polaridad, `bad_raw`, validación (solapes, sentidos, tipos), revisión y huella, persistencia
  en `mapping.json` y API `/api/v1/mapping`.
- Codec S7 big-endian con casos límite y puente `MappingBridge` con memoria de PLC simulada;
  escritura al PLC con doble permiso (desactivada por defecto).
- Doc 19.

## [0.1.0] - 2026-12-02

### Añadido
- Backend FastAPI/Pydantic v2 con validación de planta (códigos de error y avisos).
- Componentes: depósitos de agua y gas (aire, H2) multipuerto, válvulas, motores y compresores
  con protecciones físicas simuladas.
- Sensores analógicos (LT, PT, TT, FT, MFT, ZT, PDT, ST, UT, AI) con ruido, offset, congelado,
  valor simulado, curvas y fallo de línea. PT/PS en puertos de compresor.
- Sensores digitales (PSH/PSL, LSH/LSL, TSH/TSL, PB, SS, ES).
- Catálogo de tipos, plantillas integradas y propias, instancias.
- Motor de simulación (hitos 1 y 2): agua, gas ideal, válvulas, motores, compresores
  (seguridad con rearme/reset, parada de golpe o con rampa, pérdida de alimentación).
- Protección de motor por sobrepresión con umbral definido por el usuario.
- Persistencia JSON de planta y plantillas (`ITWIN_DATA_DIR`).
- 407 tests; documentación en `docs/` (01–18).
