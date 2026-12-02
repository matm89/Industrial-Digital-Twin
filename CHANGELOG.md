# Registro de cambios

Formato: [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). Versionado semántico.

## [Sin publicar]

### Pendiente
- Runner en tiempo real y endpoints de control (start/pause/step/state).
- Mapping de señales y adaptador S7comm a bytes de marcas (OpenPLC por OPC UA como entorno de prueba).
- Frontend (React) e importador de P&ID (incluye derivaciones en T).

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
