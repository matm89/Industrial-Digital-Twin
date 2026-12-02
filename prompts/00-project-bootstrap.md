# Prompt 00 --- Bootstrap del proyecto

Actúa como arquitecto de software industrial y desarrollador senior
Python/TypeScript. Lee primero `CLAUDE.md` y todos los documentos de
arquitectura y roadmap.

Quiero iniciar el repositorio Industrial Twin. Antes de escribir
código: 1. Inspecciona el entorno y el repositorio actual. 2. Propón una
estructura mínima de monorepo para backend FastAPI y frontend
React/TypeScript. 3. Explica las dependencias y versiones recomendadas,
comprobando compatibilidad. 4. Define comandos de instalación,
desarrollo, lint y tests. 5. Crea un plan por commits/hitos pequeños.

Después implementa únicamente la Fase 0 del roadmap: estructura,
configuración, health check, frontend mínimo, tests y documentación de
arranque. No implementes todavía el motor físico ni conectividad PLC.

Respeta los límites arquitectónicos de `CLAUDE.md`. No añadas Docker,
base de datos, MQTT ni servicios externos salvo que exista una
justificación concreta. Al terminar ejecuta las pruebas y resume
archivos creados, comandos y resultados.
