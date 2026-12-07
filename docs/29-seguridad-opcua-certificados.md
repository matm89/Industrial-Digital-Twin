# 29 · Seguridad OPC UA con certificados

Cierra SEC-005 de la auditoría (OPC UA sin cifrado ni validación del servidor). Todo se configura
desde **Conexión PLC → OPC UA → Seguridad OPC UA**; no hacen falta ficheros ni variables de entorno.

## Qué se puede elegir

- **Política**: `None`, `Basic256Sha256`, `Aes128_Sha256_RsaOaep`, `Aes256_Sha256_RsaPss` y, solo
  por compatibilidad con equipos antiguos, `Basic256` y `Basic128Rsa15` (obsoletas, SHA-1).
- **Modo**: `Sign` (firmar) o `SignAndEncrypt` (firmar y cifrar). La política `None` va con el modo
  `None`; el modelo (`OpcUaSettings`) rechaza combinaciones incoherentes.
- **Consultar servidor** lee los endpoints que anuncia el servidor (`GetEndpoints` por un canal sin
  cifrar y sin sesión, como manda OPC UA): política, modo, nivel de seguridad, tipos de usuario
  admitidos y el certificado del servidor con sus huellas. «Usar» copia la política y el modo.

Los campos nuevos de `plc.json` (`security_policy`, `security_mode`) tienen valor por defecto
`None`: un `plc.json` antiguo sigue cargando y conecta como antes.

## Certificado de cliente

Uno por instalación (certificado de instancia de aplicación OPC UA):

- **Generar**: autofirmado, RSA 2048/3072/4096, SHA-256, con URI de aplicación
  `urn:<equipo>:IndustrialTwin` y el nombre del equipo en SubjectAltName (ambos editables), uso
  de clave para firma y cifrado y `clientAuth`. Validez por defecto 730 días.
- **Importar**: certificado (`.der`, `.crt`, `.pem`) y clave RSA (PEM o DER, PKCS#8 o PKCS#1,
  cifrada o no). Se comprueba que la clave corresponda al certificado y que este tenga URI de
  aplicación. Al conectar, la `ApplicationUri` del cliente se toma del certificado.
- **Descargar** `.der`/`.pem` (público) para darlo de confianza en el servidor.

**La clave privada nunca sale por la API** (ninguna respuesta la incluye; los tests lo comprueban).
Se guarda en `<carpeta de datos>/pki/client_key.pem` **cifrada** (PKCS#8 con contraseña aleatoria
de 256 bits), y esa contraseña va al almacén de credenciales del sistema (Administrador de
credenciales de Windows, entrada `IndustrialTwin OPC UA`). Motivo: una clave RSA en PEM no cabe en
una entrada del Administrador de credenciales (2560 bytes). Copiar la carpeta de datos a otro equipo
no basta para usar la clave. Sin carpeta de datos (modo desarrollo) todo queda en memoria.

## Certificado del servidor

Con una política distinta de `None` **solo se conecta si el certificado que presenta el servidor
está confiado**. En la tabla de endpoints cada certificado aparece como «confiado» o «sin confiar»;
«Ver y confiar…» muestra sujeto, validez y huellas SHA-256 y SHA-1 para compararlas con las del
servidor (TIA Portal muestra la SHA-1). Al confiar, el backend vuelve a pedir el certificado al
servidor y solo lo guarda si su huella es la que vio el usuario. Se guardan en
`pki/trusted/<sha256>.der`; se pueden retirar con «dejar de confiar».

Errores al conectar (tabla Transportes y explorador):

- `el servidor no ofrece <política>/<modo> (ofrece: …)`.
- `el certificado del servidor no está confiado (huella …)`.
- `client_certificate_missing` (422) si la política lo necesita y no hay certificado.

El **Explorador OPC UA** usa la misma configuración (URL, usuario y seguridad) y reabre su sesión
al cambiar certificados o confianza.

## API

| Método | Ruta (`/api/v1/plc/opcua/…`) | Qué hace |
|---|---|---|
| GET | `endpoints?url=` | Endpoints del servidor con su certificado y si está confiado |
| GET | `client-certificate` | Datos públicos del certificado de cliente (o `null`) |
| POST | `client-certificate/generate` | Genera uno autofirmado (sustituye al actual) |
| PUT | `client-certificate` | Importa certificado + clave (`certificate`, `private_key`, `key_password`) |
| DELETE | `client-certificate` | Borra certificado, clave y su secreto |
| GET | `client-certificate/download?format=der\|pem` | Descarga el certificado (público) |
| GET | `trusted` | Certificados de servidor confiados |
| POST | `trusted` | Confía (`url`, `thumbprint_sha256`) |
| DELETE | `trusted/{sha256}` | Deja de confiar |

## En TIA Portal (S7-1500)

1. Propiedades de la CPU → OPC UA → Servidor → Seguridad: activa las políticas que quieras
   (recomendado `Basic256Sha256 - Firmar y cifrar` o las `Aes…`) y desactiva «Sin seguridad» si no
   la necesitas.
2. Certificado del servidor: TIA genera uno; compila y carga. Su huella es la que se compara aquí.
3. Clientes de confianza: importa el `.der` descargado del gemelo en la lista de certificados de
   cliente de confianza, o activa «Aceptar automáticamente certificados de cliente» solo en
   pruebas. Compila y carga.
4. En el gemelo: Consultar servidor → Usar el endpoint → Ver y confiar → Guardar → Conectar.

## Verificado

Tests automáticos contra un servidor asyncua local con `None`, `Basic256Sha256/Sign` y
`Basic256Sha256/SignAndEncrypt`: lista de endpoints, rechazo de servidor no confiado, conexión y
lectura cifradas tras confiar, política no ofrecida, flujo completo por API sin que salga la clave,
importación (PEM, DER, clave cifrada, clave que no corresponde) y persistencia en disco.

**No verificado** contra un S7-1500 real ni PLCSIM Advanced. Pendiente: autenticación de usuario con
certificado X.509, validación de cadena de CA y listas de revocación (se confía por huella).
