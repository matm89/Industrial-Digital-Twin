<h1 align="center">🏭 Industrial Twin – Gemelo digital de planta con PLC Siemens</h1>

<p align="center">
  <em>Simula el proceso físico de un banco industrial y cierra el lazo con un PLC S7-1500 por S7comm u OPC UA.</em><br>
  <a href="https://github.com/matm89/Industrial-Digital-Twin">Ver repositorio</a> •
  <a href="#-ejecutable-exe--linux-sin-instalar-nada">Descargar .exe / Linux</a> •
  <a href="#-instalación">Instalación</a> •
  <a href="#-funcionalidades">Funcionalidades</a> •
  <a href="#-todos-y-próximos-pasos">TODO</a>
</p>

---

## 🌍 Visión general

**Industrial Twin** es una aplicación web *full-stack* que simula el comportamiento físico de un banco de proceso (depósitos de agua y gas, válvulas, motores, compresores, presión y caudal) para **probar la automatización de un PLC Siemens S7-1500** sin tocar la planta real.

El **PLC ejecuta el control, los interlocks y la seguridad**; el gemelo digital solo simula el proceso y devuelve al PLC las variables medidas. `WinCC Unified` supervisa el PLC directamente: el frontend del gemelo configura y diagnostica el simulador, no sustituye al SCADA.

> ⚠️ El gemelo digital **no es un sistema de seguridad funcional**. Desarrollar y probar en entorno aislado o PLCSIM; no conectar ni escribir a un PLC de producción.

---

## 🚀 Stack tecnológico

### ⚙️ Backend

| Tecnología                          | Uso                                                   |
| ----------------------------------- | ----------------------------------------------------- |
| 🐍 **Python 3.10+ / FastAPI**       | API REST (OpenAPI en `/docs`)                         |
| 🧱 **Pydantic v2**                  | Validación del modelo de planta, mapping y API        |
| 🔬 **Motor de simulación propio**   | Núcleo desacoplado de FastAPI y de los protocolos     |
| 🔌 **python-snap7** (`[s7]`)        | Adaptador S7comm a marcas/DB                          |
| 🛰️ **asyncua** (`[opcua]`)          | Adaptador OPC UA                                      |
| 🧪 **pythonnet** (`[plcsim]`)       | Adaptador S7-PLCSIM Advanced (solo Windows)           |
| 📐 **pypdfium2**                    | Lectura de P&ID en PDF y fondo de la Vista SCADA      |
| 🤖 **anthropic** (`[ai]`)           | Lector de P&ID con IA (opcional, desactivado por defecto) |
| 🔐 **keyring**                      | Contraseñas en el almacén de credenciales del sistema |
| 💾 **JSON**                         | Persistencia de planta, mapping y conexión (sin secretos) |
| ✅ **pytest · ruff · mypy**         | Tests, formato y tipos                                |

### 🧩 Frontend

| Tecnología                     | Uso                                                      |
| ------------------------------ | -------------------------------------------------------- |
| ⚛️ **React 18 + TypeScript**   | Interfaz                                                 |
| ⚡ **Vite**                    | Desarrollo y *build* (≈ 109 KB gzip)                      |
| 🎨 **CSS propio**              | Estilo tipo MES, sin librerías de UI                     |
| 📐 **Formularios por esquema** | Se generan desde el OpenAPI del backend                  |
| 📏 **Selector de unidades**    | El FE convierte a SI antes de hablar con el BE           |

---

## ⚗️ Cómo funciona

1. Se **modela la planta** en el frontend: equipos desde plantilla, conexiones entre puertos y sensores. También se pueden importar desde un listado o un P&ID.
2. El **mapping** asocia cada señal interna con una marca/DB S7, un nodo OPC UA o una variable de PLCSIM Advanced (tags, direcciones y escalados los define el usuario).
3. El **motor de simulación** avanza el estado físico con su propio reloj; un **enlace PLC** en hilo propio lee las órdenes del PLC y publica las medidas.
4. La pantalla de **Simulación** permite arrancar, pausar, forzar valores y provocar fallos de sensor o de línea.

```
Frontend React → FastAPI → Motor de simulación
Motor de simulación ↔ Mapping y puente ↔ Enlace PLC (hilo propio) ↔ Adaptadores S7comm / OPC UA / PLCSIM ↔ S7-1500 / OpenPLC / PLCSIM Advanced
```

**Seguridad por defecto:** el modo es solo lectura. Escribir al PLC exige cuatro permisos a la vez (mapping, sesión, puente y adaptador); ver [`docs/22-conectividad-plc-real.md`](docs/22-conectividad-plc-real.md).

---

## 💾 Ejecutable (.exe / Linux): sin instalar nada

La forma más rápida de lanzarlo, sin Python ni Node: descarga el ejecutable de la
[última Release](https://github.com/matm89/Industrial-Digital-Twin/releases/latest).

| Sistema | Fichero |
| ------- | ------- |
| 🪟 Windows 10/11 x64 | `IndustrialTwin-windows-x64.exe` |
| 🐧 Linux x64 (Ubuntu 22.04, Debian 12 o posterior) | `IndustrialTwin-linux-x64` |

```powershell
# Windows: doble clic en el .exe, o desde una consola:
.\IndustrialTwin-windows-x64.exe
```

```bash
# Linux
chmod +x IndustrialTwin-linux-x64
./IndustrialTwin-linux-x64
```

Se abre el navegador en `http://127.0.0.1:8000`; la consola muestra el log. **Cerrar el
navegador o la consola detiene el gemelo**. Opciones: `--port 8100`, `--no-browser`, `--no-update`,
`--keep-running` (sigue en marcha sin navegador), `--version`.

- 🔄 **Se actualiza solo**: al arrancar busca una Release más nueva en GitHub, la descarga, comprueba
  su SHA-256 y se reinicia con ella. Sin red, sigue con la versión que tiene. Nunca se actualiza con
  una simulación en marcha: si sale una versión con la app abierta, la cabecera muestra
  «⬆ GitHub vX.Y.Z» y basta con reiniciarla.
- 💾 Los datos se guardan fuera del ejecutable (`%LOCALAPPDATA%\IndustrialTwin\data` o
  `~/.local/share/industrial-twin`), así que sobreviven a las actualizaciones.
- ⚠️ El `.exe` no está firmado: la primera vez Windows SmartScreen puede avisar
  («Más información → Ejecutar de todas formas»).

Detalle, publicación de versiones y compilación local en
[`docs/23-empaquetado-y-actualizacion.md`](docs/23-empaquetado-y-actualizacion.md).

---

## 🧩 Instalación

Para desarrollar o ejecutar desde el código fuente.

### 1️⃣ Clonar el repositorio

```bash
git clone https://github.com/matm89/Industrial-Digital-Twin.git
cd Industrial-Digital-Twin
```

### 2️⃣ Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"            # [dev] incluye los extras [s7], [opcua] y [ai]
uvicorn app.main:app --reload      # http://127.0.0.1:8000/docs
```

### 3️⃣ Frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173 (proxy /api → http://127.0.0.1:8000)
npm run build      # genera frontend/dist; FastAPI lo sirve en /
```

### 4️⃣ Variables de entorno (opcional)

```env
ITWIN_HOST=127.0.0.1
ITWIN_PORT=8000
ITWIN_CORS_ORIGINS=["http://localhost:5173"]
ITWIN_DATA_DIR=./data      # vacío = solo memoria
ITWIN_UPDATE_CHECK=true    # la API consulta la última Release de GitHub
ITWIN_AUTO_UPDATE=true     # solo ejecutable: actualizarse al arrancar
ITWIN_CREDENTIAL_STORE=keyring   # memory = las contraseñas se pierden al cerrar
```

> Nunca incluyas credenciales reales; mantén `.env.example` al día.

### 5️⃣ Tests y calidad

```bash
cd backend
ruff check . ; ruff format --check . ; mypy app ; pytest     # 863 tests
```

### 6️⃣ Publicar una versión (genera el .exe y el binario Linux)

```bash
# 1. Subir la versión en backend/app/__init__.py y frontend/package.json + sección en CHANGELOG.md
git tag vX.Y.Z && git push origin vX.Y.Z
# 2. GitHub Actions pasa los tests, compila en Windows y Linux y publica la Release
```

### 7️⃣ Sondeo de un PLC (solo lectura)

```bash
python -m app.plc.probe --help     # s7 | opcua | plcsim; nunca escribe
```

---

## 🧭 Funcionalidades

```
✅ Depósitos de agua y de gas (aire/H2), válvulas on/off o proporcionales, motores y compresores
✅ Plantillas sin fluido ni tamaño fijos (el fluido/gas y el volumen se eligen al añadir)
✅ Ids tipo tag de planta (03-XV-101, hasta 64 caracteres)
✅ Sensores analógicos y digitales con ruido, fallos, valores forzados y fallo de línea
✅ Entradas analógicas de planta como componentes (valor de proceso simulado para la lógica del PLC): 4-20 mA / 0-10 V, crudo y valores de fallo por entrada
✅ Presostatos y flujostatos NA/NC con avería de bloqueo (no conmuta / se queda disparado)
✅ Motor de simulación en tiempo real (iniciar, pausar, paso, cadencia/velocidad)
✅ Mapping de señales configurable (S7 marcas/DB y OPC UA, incluido nsu=)
✅ Adaptadores S7comm y OPC UA verificados con servidores de software
✅ Adaptador S7-PLCSIM Advanced por nombre simbólico (sin probar aún contra PLCSIM real)
✅ OPC UA con certificados: políticas de seguridad, certificado de cliente y servidores confiados
✅ Exploradores OPC UA y S7 (variables de TIA Portal) para enlazar señales y comprobar el mapping
✅ Importador de equipos desde listado (.xlsx/.csv), DXF, texto o P&ID en PDF, con reglas tag → equipo
✅ Lectura de P&ID escaneados con IA (opcional, con API key propia)
✅ Vista SCADA: P&ID de fondo, equipos 2D con su estado y órdenes del PLC
✅ Guías «Cómo configurar» en todas las pestañas
✅ Selector de unidad en cada parámetro (Pa/bar/psi, K/°C/°F, kW, L…)
✅ Persistencia en JSON y API documentada con OpenAPI
✅ Ejecutables .exe / Linux con autoactualización desde las Releases de GitHub
❎ Prueba con PLC real / OpenPLC (pendiente)
❎ Suscripciones OPC UA (pendiente; hoy se sondea)
```

### 🖥️ Pantallas

| Pantalla          | Qué permite                                                                                  |
| ----------------- | -------------------------------------------------------------------------------------------- |
| **Equipos**       | Maestro–detalle de equipos y entradas analógicas y digitales: señales, parámetros, PLC, sensores y conexiones; duplicar un equipo; importar desde listado o P&ID |
| **Mapping PLC**   | Revisar señales mapeadas y sin mapear; editar la dirección de cada señal; exploradores OPC UA y S7 |
| **Conexión PLC**  | Configurar S7comm, OPC UA (con certificados) o PLCSIM, conectar/desconectar y habilitar escritura con confirmación |
| **Simulación**    | Controlar la simulación, órdenes manuales, señales al PLC, eventos, forzados y fallos        |
| **Vista SCADA**   | Ver el P&ID con los equipos encima, su estado y las órdenes del PLC; colocar los símbolos    |

---

## 🧱 Estructura del proyecto

```bash
Industrial-Digital-Twin/
├── backend/              # API FastAPI
│   ├── app/
│   │   ├── api/          # Endpoints REST
│   │   ├── domain/       # Componentes, sensores, catálogo y plantillas
│   │   ├── sim/          # Motor de simulación y runner
│   │   ├── mapping/      # Modelo del mapping, validación y variables de TIA Portal
│   │   ├── plc/          # Puente, enlace, adaptadores S7comm / OPC UA / PLCSIM, exploradores y sondeo
│   │   ├── plant_import/ # Importador de equipos y lectores de P&ID
│   │   └── synoptic/     # Vista SCADA: fondo del P&ID y posición de los equipos
│   └── tests/
├── frontend/             # React + TypeScript (Vite)
│   └── src/
├── packaging/            # Spec de PyInstaller y lanzador del ejecutable
├── .github/workflows/    # Release: compila .exe y binario Linux con cada etiqueta vX.Y.Z
├── docs/                 # Diseño (01–10) y notas de implementación (11–33)
├── prompts/              # Prompts de arranque para Claude Code
├── CHANGELOG.md          # Registro de cambios por versión
└── README.md
```

📚 Para empezar a desarrollar: lee [`CLAUDE.md`](CLAUDE.md), [`docs/01-architecture.md`](docs/01-architecture.md) y [`docs/09-development-roadmap.md`](docs/09-development-roadmap.md).

---

## 🧰 TODOs y próximos pasos

| Área               | Tarea                                                         | Estado         |
| ------------------ | ------------------------------------------------------------- | -------------- |
| 🧪 Laboratorio     | Prueba con OpenPLC v4 (OPC UA) y después S7comm a marcas      | 🔜 Planificado |
| 🧪 Laboratorio     | Prueba del adaptador PLCSIM contra PLCSIM Advanced real       | 🔜 Planificado |
| 🔌 PLC             | Prueba con un S7-1500 real (solo con autorización explícita)  | 🔜 Planificado |
| 🔐 Seguridad       | OPC UA con certificados                                       | ✅ v0.20.0      |
| 📡 Comunicación    | Suscripciones OPC UA en lugar de sondeo                       | 🔜 Planificado |
| 🖥️ Frontend        | Sensores de operador/conexión y sensores sin equipo desde UI  | 🔜 Planificado |
| 📡 Comunicación    | Telemetría por WebSocket (hoy sondeo cada 0,5 s)              | 🔜 Planificado |
| 📐 Importador      | Equipos desde listado/P&ID (xlsx, csv, DXF, texto) con reglas  | ✅ v0.22.0      |
| 📐 Lector P&ID      | PDF vectorial (tags ISA, burbujas, confianza) + IA opcional    | ✅ v0.23.0      |
| 🖥️ Vista SCADA     | P&ID de fondo sin texto, equipos 2D con estado y órdenes PLC  | ✅ v0.24.0      |
| 📐 Importador      | Conexiones del P&ID (líneas, derivaciones en T)                | 🔜 Planificado |
| 📦 Empaquetado     | `.exe` / Linux con autoactualización                          | ✅ Hecho       |
| 🔏 Empaquetado     | Firma de código del `.exe` (evita el aviso de SmartScreen)    | 🔜 Planificado |
| 🧹 Calidad         | Corregir los avisos de `mypy` en tests; test automático de unidades del FE | 🔜 Planificado |

---

## 🔒 Seguridad

- Escritura al PLC **vetada por defecto**; lista de señales escribibles explícita en el mapping.
- Servicios solo en localhost; la API rechaza hosts ajenos (DNS rebinding) y cambios sin la cabecera `X-Industrial-Twin` (CSRF); ver [`docs/26-seguridad-api-local.md`](docs/26-seguridad-api-local.md).
- Contraseñas OPC UA en el almacén de credenciales del sistema, por servidor y usuario; sin credenciales en el repositorio.
- Con certificados, OPC UA solo conecta con **servidores confiados** y la clave privada se guarda cifrada; ver [`docs/29-seguridad-opcua-certificados.md`](docs/29-seguridad-opcua-certificados.md).
- El lector con IA está **desactivado por defecto**; al usarlo, las páginas del plano se envían a la API de Anthropic.
- Las decisiones físicas, tags y escalados concretos los define el usuario en el mapping.
