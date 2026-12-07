"""Configuración de la conexión con el PLC (persistida en ``plc.json``).

No contiene secretos: la contraseña de OPC UA se guarda en el almacén de credenciales del sistema
(o, por compatibilidad, en una variable ``ITWIN_OPCUA_*`` indicada por ``password_env``) y la clave
privada del certificado de cliente, cifrada fuera de este fichero (``app.plc.pki``).
Tampoco guarda si la escritura al PLC está habilitada: esa decisión es de cada sesión
(``PUT /plc/write-enabled``) y siempre arranca vetada.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class S7Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(min_length=1, max_length=255)
    rack: int = Field(default=0, ge=0, le=7)
    slot: int = Field(default=1, ge=0, le=31)
    port: int = Field(default=102, ge=1, le=65535)


SecurityPolicyName = Literal[
    "None",
    "Basic128Rsa15",
    "Basic256",
    "Basic256Sha256",
    "Aes128Sha256RsaOaep",
    "Aes256Sha256RsaPss",
]
SecurityModeName = Literal["None", "Sign", "SignAndEncrypt"]


class OpcUaSettings(BaseModel):
    """Servidor OPC UA. Con política distinta de ``None`` se conecta con el certificado de cliente
    de la app y solo a un servidor cuyo certificado esté confiado (``app.plc.pki``)."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(pattern=r"^opc\.tcp://\S+$", max_length=255)
    username: str | None = Field(default=None, max_length=128)
    password_env: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*$",
        description="Nombre de la variable de entorno que contiene la contraseña",
    )
    security_policy: SecurityPolicyName = Field(
        default="None", description="Política de seguridad del endpoint (None = sin cifrar)"
    )
    security_mode: SecurityModeName = Field(
        default="None", description="Modo de seguridad de mensajes: None, Sign o SignAndEncrypt"
    )

    @model_validator(mode="after")
    def _credentials(self) -> "OpcUaSettings":
        if self.password_env is not None and self.username is None:
            raise ValueError("password_env exige username")
        if (self.security_policy == "None") != (self.security_mode == "None"):
            raise ValueError(
                "La política None va con el modo None; las demás, con Sign o SignAndEncrypt"
            )
        return self


class PlcSimSettings(BaseModel):
    """Instancia de S7-PLCSIM Advanced (solo Windows, con PLCSIM Advanced instalado).

    ``api_dll`` es la ruta de ``Siemens.Simatic.Simulation.Runtime.Api.x64.dll``; sin ella se
    busca la versión más reciente en la ruta de instalación estándar. La DLL es de Siemens y
    nunca se distribuye con la aplicación.
    """

    model_config = ConfigDict(extra="forbid")

    instance: str = Field(min_length=1, max_length=64, pattern=r"^[^\x00-\x1f]+$")
    api_dll: str | None = Field(default=None, min_length=1, max_length=260)


class PlcConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    s7: S7Settings | None = None
    opcua: OpcUaSettings | None = None
    plcsim: PlcSimSettings | None = None
    timeout_s: float = Field(default=2.0, ge=0.2, le=30.0, allow_inf_nan=False)
    reconnect_s: float = Field(default=2.0, ge=0.0, le=60.0, allow_inf_nan=False)
    poll_s: float = Field(default=0.05, ge=0.01, le=5.0, allow_inf_nan=False)
    stale_after_s: float = Field(
        default=1.0,
        ge=0.1,
        le=60.0,
        allow_inf_nan=False,
        description="Una lectura más vieja que esto cuenta como pérdida de comunicación",
    )
    on_comm_loss: Literal["hold", "safe_state"] = Field(
        default="hold",
        description="hold: mantiene las últimas órdenes; safe_state: como pérdida de alimentación",
    )

    @model_validator(mode="after")
    def _timing(self) -> "PlcConfig":
        if self.stale_after_s <= self.poll_s:
            raise ValueError("stale_after_s debe ser mayor que poll_s")
        return self
