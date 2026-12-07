import { useState, type ReactNode } from "react";
import { Modal, Tabs } from "../components";

type Topic = "general" | "s7" | "s7explorer" | "opcua" | "opcuasec" | "plcsim" | "tiempos";

const TOPICS: { id: Topic; label: string }[] = [
  { id: "general", label: "Pasos" },
  { id: "s7", label: "S7comm" },
  { id: "s7explorer", label: "Explorador S7" },
  { id: "opcua", label: "OPC UA" },
  { id: "opcuasec", label: "OPC UA con certificados" },
  { id: "plcsim", label: "PLCSIM Advanced" },
  { id: "tiempos", label: "Tiempos y fallos" },
];

const C = ({ children }: { children: ReactNode }) => <code>{children}</code>;

function General() {
  return (
    <>
      <p>
        El gemelo simula el proceso; el PLC sigue mandando (control, enclavamientos y seguridad).
        Para enlazarlos:
      </p>
      <ol>
        <li>
          <b>Mapping PLC</b>: asigna a cada señal su transporte (S7comm, OPC UA o PLCSIM) y su
          dirección, nodo o variable. Solo se conectan los transportes que usa el mapping activo.
        </li>
        <li>
          <b>Conexión PLC</b> (esta pantalla): marca esos transportes, rellena sus datos y pulsa{" "}
          <b>Guardar</b>.
        </li>
        <li>
          Pulsa <b>Conectar</b>. La tabla «Transportes» muestra el estado de cada enlace y su último
          error. Si el servidor no responde, el enlace sigue reintentando solo.
        </li>
        <li>
          Comprueba en <b>Simulación</b> que llegan las órdenes del PLC con la escritura vetada.
        </li>
        <li>
          Solo cuando todo cuadre y con autorización, <b>Habilitar escritura…</b>: el gemelo escribe
          las medidas de las señales con «escritura autorizada». Se veta sola al desconectar.
        </li>
      </ol>
      <p className="hint">
        Usa siempre un PLC de pruebas o PLCSIM en una red aislada. El gemelo no es un sistema de
        seguridad funcional. Para cambiar la configuración hay que desconectar antes.
      </p>
    </>
  );
}

function S7() {
  return (
    <>
      <p>Acceso directo a marcas (M) y bloques de datos (DB) por S7comm.</p>
      <h4>En la app</h4>
      <ul>
        <li><b>Host / IP</b>: dirección de la CPU, p. ej. <C>192.168.0.10</C>.</li>
        <li><b>Rack</b> y <b>Slot</b>: en S7-1200/1500 normalmente rack 0 y slot 1 (compruébalo en tu configuración de hardware).</li>
        <li><b>Puerto</b>: 102 (ISO-on-TCP), salvo que uses una pasarela.</li>
        <li>En el mapping: área <C>M</C> o <C>DB</C>, número de DB, byte y bit (BOOL) y tipo (INT, REAL…).</li>
      </ul>
      <h4>En TIA Portal (S7-1500)</h4>
      <ul>
        <li>Propiedades de la CPU → Protección y seguridad → Mecanismos de conexión → <b>Permitir acceso vía comunicación PUT/GET del interlocutor remoto</b>.</li>
        <li>En cada DB que use el gemelo: propiedades → desmarcar <b>Acceso optimizado al bloque</b>, y compilar y cargar.</li>
        <li>Los offsets del mapping deben coincidir con la columna «Offset» del DB tras compilar.</li>
      </ul>
      <p>
        Para no escribir offsets a mano, importa las variables de TIA Portal en <b>Mapping PLC → Explorador S7</b> y enlaza
        cada una con su señal (ver «Explorador S7» en esta ayuda).
      </p>
      <p className="hint">
        Antes de conectar puedes comprobar el enlace sin escribir nada:{" "}
        <C>python -m app.plc.probe s7 --host &lt;ip&gt; --read DB1:0:REAL</C>.
      </p>
    </>
  );
}

function S7Explorer() {
  return (
    <>
      <p>
        S7comm (PUT/GET) solo lee y escribe bytes: no puede preguntar al PLC cómo se llaman sus variables. Por eso el
        Explorador S7 trabaja con lo que exportas de TIA Portal y calcula las direcciones por ti.
      </p>
      <h4>Qué exportar de TIA Portal</h4>
      <ul>
        <li>
          <b>DB de intercambio</b> (lo habitual): en el árbol del proyecto selecciona las DB → clic derecho →{" "}
          <b>Generar fuente a partir de bloques</b> → <b>Incluir todos los bloques dependientes</b>. Se guarda un{" "}
          <C>.db</C> (y <C>.udt</C> si usan tipos de datos PLC). Importa todos los ficheros a la vez.
        </li>
        <li>
          <b>Marcas</b>: abre la tabla de variables PLC → botón <b>Exportar</b> → fichero <C>.xlsx</C>. Las entradas y
          salidas (<C>%I</C>/<C>%Q</C>) se muestran pero no se enlazan: el mapping S7 usa marcas y DB.
        </li>
        <li>
          También vale un <C>.csv</C> con columnas <C>Name</C>, <C>Data Type</C> y <C>Logical Address</C> (p. ej.{" "}
          <C>%DB5.DBD4</C>).
        </li>
      </ul>
      <h4>En la app</h4>
      <ol>
        <li>Pulsa <b>Importar ficheros…</b> y elige los ficheros exportados.</li>
        <li>
          Escribe el <b>número de cada DB</b> (la fuente no lo incluye; en TIA se ve como <C>DB_Twin [DB5]</C>). Se
          recuerda al reimportar.
        </li>
        <li>Elige una variable del árbol, la señal y pulsa <b>Enlazar</b>: se guarda en el mapping con área, DB, byte, bit y tipo.</li>
        <li>
          <b>Comprobar mapping</b> revisa cada señal S7: que haya una variable importada en esa dirección, que el tipo
          encaje y que la DB no sea optimizada. Si hay conexión S7 configurada (no hace falta conectar), además lee la
          dirección del PLC y muestra el valor.
        </li>
      </ol>
      <p className="hint">
        Las direcciones se calculan con las reglas de acceso estándar (no optimizado). Una DB con «Acceso optimizado al
        bloque» se importa sin direcciones: desmárcalo, compila y vuelve a generar la fuente. Si cambias la DB en TIA,
        reimporta el fichero para recalcular los offsets.
      </p>
    </>
  );
}

function OpcUa() {
  return (
    <>
      <p>Lectura y escritura por NodeId en el servidor OPC UA del PLC, de OpenPLC o de una pasarela.</p>
      <h4>En la app</h4>
      <ul>
        <li>
          <b>URL</b>: <C>opc.tcp://host:puerto</C> y, si el servidor la tiene, su ruta. El S7-1500
          usa el puerto 4840 por defecto, p. ej. <C>opc.tcp://192.168.0.10:4840</C>.
        </li>
        <li><b>Usuario</b>: déjalo vacío para acceso anónimo.</li>
        <li>
          <b>Contraseña</b>: con usuario, escríbela y pulsa <b>Guardar contraseña</b>. Se guarda
          cifrada en el almacén de credenciales del sistema (Administrador de credenciales de
          Windows), <b>una por servidor y usuario</b>: si cambias la URL o el usuario, la pantalla
          te dice si ese servidor ya tiene una. Para cambiarla, escribe otra y guárdala; para
          quitarla, <b>Borrar</b>. Nunca se escribe en los ficheros del proyecto.
        </li>
        <li>
          En el mapping, el NodeId de cada variable: <C>ns=3;s="DB_Twin"."Level"</C> o, mejor,
          con la URI del espacio de nombres, que no cambia entre arranques:{" "}
          <C>nsu=urn:mi-servidor;s=Tank01.Level</C>.
        </li>
      </ul>
      <h4>En TIA Portal (S7-1500)</h4>
      <ul>
        <li>Propiedades de la CPU → OPC UA → Servidor → <b>Activar servidor OPC UA</b> (requiere licencia de runtime OPC UA).</li>
        <li>Variables visibles: en el DB, marca «Accesible desde HMI/OPC UA» y, para las que el gemelo escribe, «Escribible desde HMI/OPC UA».</li>
        <li>Usuarios: en «Autenticación de usuarios», añade el usuario y la contraseña que pondrás aquí, o permite el acceso de invitado.</li>
        <li>
          Política de seguridad: con «None» todo viaja sin cifrar (también la contraseña). Para
          cifrar con certificados, mira la pestaña <b>OPC UA con certificados</b>.
        </li>
      </ul>
      <p className="hint">
        Para localizar NodeIds, usa <b>Mapping PLC → Explorador OPC UA</b>: navega el servidor y enlaza cada
        variable con su señal. También puedes copiarlos de un cliente como UaExpert; el NodeId debe ir
        completo (<C>ns=3;s=...</C>), no solo el nombre de la variable.
      </p>
    </>
  );
}

function OpcUaSec() {
  return (
    <>
      <p>
        Canal firmado o cifrado con certificados: nadie en la red puede leer la contraseña ni
        suplantar al PLC. Se configura todo en <b>Conexión PLC → OPC UA → Seguridad OPC UA</b>.
      </p>
      <h4>En la app</h4>
      <ol>
        <li>Escribe la <b>URL</b> y pulsa <b>Consultar servidor</b>: aparecen las políticas y modos que ofrece y su certificado.</li>
        <li>
          Pulsa <b>Usar</b> en el endpoint que quieras. Recomendado: <C>Basic256Sha256</C>,{" "}
          <C>Aes128_Sha256_RsaOaep</C> o <C>Aes256_Sha256_RsaPss</C> con <b>Firmar y cifrar</b>.
          <C>Basic256</C> y <C>Basic128Rsa15</C> están obsoletas: solo para equipos antiguos.
        </li>
        <li>
          <b>Certificado de cliente</b>: pulsa <b>Generar certificado…</b> (o <b>Importar…</b> si tu
          empresa te da uno, con su clave privada). Después <b>Descargar .der</b>.
        </li>
        <li>
          <b>Certificado del servidor</b>: pulsa <b>Ver y confiar…</b>, compara la huella con la del
          servidor y, si coincide, <b>Confiar en este certificado</b>. Sin confiarlo no se conecta.
        </li>
        <li>Pulsa <b>Guardar</b> y <b>Conectar</b>. El Explorador OPC UA usa la misma seguridad.</li>
      </ol>
      <h4>En TIA Portal (S7-1500)</h4>
      <ul>
        <li>Propiedades de la CPU → OPC UA → Servidor → <b>Seguridad</b>: activa las políticas que vayas a usar (y quita «Sin seguridad» si no la necesitas).</li>
        <li>En <b>Clientes de confianza</b>, importa el <C>.der</C> del gemelo (o, solo en pruebas, «Aceptar automáticamente certificados de cliente»). Compila y carga.</li>
        <li>La huella del certificado del servidor está en esa misma pantalla (TIA muestra la SHA-1; la app enseña SHA-1 y SHA-256).</li>
      </ul>
      <p className="hint">
        La clave privada se guarda cifrada en la carpeta de datos y su contraseña en el Administrador
        de credenciales de Windows: la app nunca la muestra ni deja descargarla. Si regeneras el
        certificado, vuelve a confiarlo en el servidor. Errores típicos en «Transportes»: «el servidor
        no ofrece …» (elige otro endpoint) y «el certificado del servidor no está confiado».
      </p>
    </>
  );
}

function PlcSim() {
  return (
    <>
      <p>
        Conexión directa a un PLC virtual de S7-PLCSIM Advanced (solo Windows) por nombre simbólico
        de variable. Funciona también con DB optimizados.
      </p>
      <h4>En la app</h4>
      <ul>
        <li><b>Instancia</b>: el nombre de la instancia tal como aparece en el Control Panel de PLCSIM Advanced.</li>
        <li>
          <b>DLL de la API</b>: déjalo vacío para usar la versión instalada más reciente. Si la
          indicas, debe ser una ruta local que termine en{" "}
          <C>Siemens.Simatic.Simulation.Runtime.Api.x64.dll</C> (nunca una ruta de red).
        </li>
        <li>En el mapping, el símbolo de cada variable, p. ej. <C>DB_TwinToPLC.Tank01.Level</C>.</li>
      </ul>
      <h4>En PLCSIM Advanced</h4>
      <ul>
        <li>Crea y arranca la instancia (Run o Stop: la memoria debe estar accesible) y carga el programa desde TIA Portal.</li>
        <li>Tras cargar un programa nuevo, desconecta y vuelve a conectar para refrescar la lista de variables.</li>
      </ul>
    </>
  );
}

function Tiempos() {
  return (
    <>
      <ul>
        <li><b>Timeout</b>: espera máxima de cada operación de red antes de darla por fallida (0,2–30 s).</li>
        <li><b>Espera reconexión</b>: pausa entre reintentos tras perder el enlace (0–60 s). El primer reintento es inmediato.</li>
        <li><b>Sondeo</b>: cada cuánto se leen las órdenes del PLC y se escriben las medidas (0,01–5 s).</li>
        <li><b>Lectura caduca</b>: una lectura más vieja que esto cuenta como pérdida de comunicación; debe ser mayor que el sondeo.</li>
        <li>
          <b>Si falla el enlace</b>: <i>Mantener las últimas órdenes</i> (el PLC real sigue mandando) o{" "}
          <i>Estado seguro</i> (como una pérdida de alimentación: válvulas a su posición de fallo y
          motores parados, que no rearrancan solos).
        </li>
      </ul>
      <p className="hint">
        Valores de partida razonables en red local: timeout 2 s, reconexión 2 s, sondeo 0,05 s,
        lectura caduca 1 s.
      </p>
    </>
  );
}

export function PlcHelp({ onClose }: { onClose: () => void }) {
  const [topic, setTopic] = useState<Topic>("general");
  return (
    <Modal
      wide
      title="Cómo configurar las conexiones con el PLC"
      onClose={onClose}
      footer={<button className="btn primary" onClick={onClose}>Cerrar</button>}
    >
      <div className="help">
        <Tabs tabs={TOPICS} active={topic} onChange={setTopic} />
        <div className="help-body">
          {topic === "general" && <General />}
          {topic === "s7" && <S7 />}
          {topic === "s7explorer" && <S7Explorer />}
          {topic === "opcua" && <OpcUa />}
          {topic === "opcuasec" && <OpcUaSec />}
          {topic === "plcsim" && <PlcSim />}
          {topic === "tiempos" && <Tiempos />}
        </div>
      </div>
    </Modal>
  );
}
