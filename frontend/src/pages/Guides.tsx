/**
 * Guías «Cómo configurar» de cada pantalla, para usuarios nuevos. Solo texto: describen la
 * interfaz y no hacen cálculos ni llamadas a la API. La de Conexión PLC está en PlcHelp.tsx.
 */
import { C, FirstSteps, type HelpTopic } from "../help";
import { ImportAiHelp, ImportHelp } from "./EquipmentImport";
import { S7ExplorerHelp } from "./PlcHelp";

// ───────────────────────────── Equipos ─────────────────────────────

function EquipmentSteps() {
  return (
    <>
      <p>En esta pantalla se define la planta que simula el gemelo. Para montar una desde cero:</p>
      <ol>
        <li>
          Pulsa <b>+</b> en «Lista de equipos», elige una <b>plantilla</b> (depósito, bomba, válvula, tubería…) y
          escribe su ID (p. ej. <C>TK-101</C>; letras, números, «-» y «_») y su nombre. Según la plantilla te pide
          también el fluido o gas y el volumen. También puedes crear muchos a la vez con{" "}
          <b>Importar…</b> (apartado «Importar equipos»).
        </li>
        <li>
          Para un equipo <b>parecido</b> a otro que ya tienes, selecciónalo y pulsa <b>Duplicar…</b>: copia sus
          parámetros y, si quieres, sus sensores, con ID nuevos que puedes cambiar. No copia las conexiones, el
          mapping al PLC, los fallos ni los forzados.
        </li>
        <li>Selecciona el equipo en la lista. A la derecha aparece su ficha con cuatro pestañas.</li>
        <li>
          <b>Parámetros</b>: pulsa <b>Editar parámetros</b> y ajusta volúmenes, caudales, carreras, límites…
          Cada campo numérico tiene un selector de unidad (bar, kPa, m³/h, L/min…): elige la tuya y la app
          recordará la preferencia.
        </li>
        <li>
          <b>Conexiones</b>: pulsa <b>+ Nueva conexión</b> y une cada puerto del equipo con el puerto de otro (p. ej.
          la salida del depósito con la aspiración de la bomba).
        </li>
        <li>
          <b>Sensores</b>: pulsa <b>+ Nuevo sensor</b> para añadir lo que medirá el PLC (nivel, presión, caudal,
          finales de carrera…).
        </li>
        <li>
          <b>Señales</b>: muestra las órdenes que recibe el equipo y las medidas que entrega. Se mapean al PLC en{" "}
          <b>Mapping PLC</b>.
        </li>
      </ol>
      <p className="hint">
        Los filtros de la izquierda (Tipo, Nombre, ID, Estado) ayudan a encontrar equipos con avisos o errores. Los
        cambios se guardan al momento en el proyecto; para que la simulación los use, vuelve a pulsar «Cargar planta»
        en Simulación.
      </p>
    </>
  );
}

function EquipmentLinks() {
  return (
    <>
      <h4>Conexiones</h4>
      <ul>
        <li>Cada conexión une un <b>puerto propio</b> con <b>su puerto</b> en otro equipo; el sentido indica por dónde entra el fluido.</li>
        <li>Un equipo <b>sin ninguna conexión</b> se puede simular aislado (aviso «suelto»): útil para probar una válvula o una bomba sola con el PLC.</li>
        <li>Un equipo <b>conectado a medias</b> (algún puerto obligatorio libre) da error y la planta no se carga hasta corregirlo.</li>
        <li>Para borrar una conexión usa la <b>×</b> de su fila. Para eliminar un equipo, quita antes sus conexiones y sensores.</li>
        <li>Para eliminar equipos, selecciónalos en la lista (<b>Ctrl</b> o <b>Mayús</b> + clic para varios) y pulsa <b>Supr</b> o «Eliminar».</li>
      </ul>
      <h4>Estado del equipo</h4>
      <ul>
        <li>Los avisos (amarillo) y errores (rojo) de la validación salen encima de las pestañas, con el motivo.</li>
        <li>Corrige los errores antes de ir a Simulación: con errores la planta no se puede cargar.</li>
      </ul>
    </>
  );
}

function EquipmentSensors() {
  return (
    <>
      <h4>Sensores de un equipo</h4>
      <ul>
        <li>Miden el proceso simulado del equipo: nivel de un depósito, presión o caudal de una línea, posición de una válvula…</li>
        <li>Analógicos: rango de medida y señal eléctrica (<C>4-20 mA</C> o <C>0-10 V</C>). Digitales: umbral o condición que activa el bit.</li>
        <li>
          Su dirección en el PLC, el crudo (p. ej. <C>0 … 27648</C>) y los valores de hilo roto o cortocircuito se
          configuran en <b>Mapping PLC</b>.
        </li>
      </ul>
      <h4>Entradas analógicas de planta</h4>
      <ul>
        <li>
          Son valores de proceso propios que no salen de ningún equipo (p. ej. una temperatura ambiente). Se crean con{" "}
          <b>+</b> en la lista, eligiendo «Entrada analógica».
        </li>
        <li>
          Su ficha tiene las pestañas <b>Parámetros</b> (rango y señal), <b>PLC</b> (dirección y crudo:{" "}
          <b>Configurar PLC</b>), <b>Simulación</b> (valor o curva que sigue) y <b>Señales</b>.
        </li>
      </ul>
      <h4>Entradas digitales de planta</h4>
      <ul>
        <li>
          Son bits propios que no salen de ningún equipo (p. ej. un permiso externo o un contacto de puerta). Se crean con{" "}
          <b>+</b> en la lista, eligiendo «Entrada digital» y su tipo: genérica, pulsador, selector o seta de emergencia.
        </li>
        <li>
          En <b>Parámetros</b> eliges su estado inicial y el contacto (<C>NA</C> o <C>NC</C>); en <b>PLC</b>, su
          dirección. Durante la simulación se pone a 1 o a 0 en «Forzados y fallos de sensores».
        </li>
      </ul>
      <p className="hint">
        Para probar fallos (sensor congelado, hilo roto, interruptor pegado…) no hace falta cambiar nada aquí: se
        fuerzan durante la simulación en el panel «Forzados y fallos de sensores».
      </p>
    </>
  );
}

type EquipmentTopic = "inicio" | "pasos" | "conexiones" | "sensores" | "importar" | "ia";

export const EQUIPMENT_GUIDE: HelpTopic<EquipmentTopic>[] = [
  { id: "inicio", label: "Primeros pasos", body: <FirstSteps here="equipos" /> },
  { id: "pasos", label: "Crear equipos", body: <EquipmentSteps /> },
  { id: "conexiones", label: "Conexiones y estado", body: <EquipmentLinks /> },
  { id: "sensores", label: "Sensores y entradas", body: <EquipmentSensors /> },
  { id: "importar", label: "Importar equipos", body: <ImportHelp /> },
  { id: "ia", label: "Lector P&ID con IA", body: <ImportAiHelp /> },
];

// ───────────────────────────── Mapping PLC ─────────────────────────────

function MappingSteps() {
  return (
    <>
      <p>
        El mapping dice, para cada señal de la planta, dónde está en el PLC. Sin mapping, la señal solo existe dentro
        del gemelo. Hay tres subpestañas: <b>Señales</b> (la tabla), <b>Explorador OPC UA</b> y <b>Explorador S7</b>.
      </p>
      <ol>
        <li>
          En <b>Señales</b>, marca <b>Solo sin mapear</b> y pulsa <b>Buscar</b> para ver lo que falta. La columna
          «Sentido» indica quién escribe: <i>PLC → gemelo</i> son órdenes (marcha, abrir…) y <i>gemelo → PLC</i> son
          medidas y estados.
        </li>
        <li>
          Haz clic en una señal para abrir su mapping, elige el <b>Transporte</b> y su dirección:
          <ul>
            <li><b>S7comm</b>: área (marcas M o DB), nº de DB, byte y bit (BOOL).</li>
            <li><b>OPC UA</b>: el NodeId completo, p. ej. <C>ns=3;s="DB_Twin"."Level"</C>.</li>
            <li><b>PLCSIM Advanced</b>: el nombre simbólico, p. ej. <C>DB_TwinToPLC.Tank01.Level</C>.</li>
          </ul>
        </li>
        <li>
          Más cómodo: usa los <b>exploradores</b> para elegir la variable del PLC y pulsar <b>Enlazar</b>; rellenan la
          dirección y el tipo por ti.
        </li>
        <li>
          Pulsa <b>Guardar</b>. Cuando la tabla no muestre errores (columna «Estado»), ve a <b>Conexión PLC</b>.
        </li>
      </ol>
      <p className="hint">
        Si cambias el mapping con la conexión abierta, el enlace sigue con el anterior hasta que desconectes y vuelvas a
        conectar. Revisión y huella cambian con cada guardado: sirven para saber qué versión del mapping está en uso.
      </p>
    </>
  );
}

function MappingFields() {
  return (
    <>
      <ul>
        <li><b>Tipo PLC</b>: tipo de la variable en el PLC (BOOL, INT, REAL…). Debe coincidir con el declarado en TIA Portal.</li>
        <li><b>Tag PLC</b>: nombre opcional para reconocer la señal; no se usa para comunicar.</li>
        <li><b>Polaridad invertida (NC)</b>: para contactos normalmente cerrados; el gemelo invierte el bit.</li>
        <li>
          <b>Aplicar escalado</b>: convierte entre la unidad SI del gemelo y el valor crudo del PLC (SI mín./máx. ↔
          crudo mín./máx.). <b>Saturar al rango</b> recorta los valores fuera de escala.
        </li>
        <li>
          <b>Entradas 4-20 mA / 0-10 V</b>: crudo típico de S7-1500 <C>0 … 27648</C> (botón <b>Valores típicos S7-1500</b>).
          Con 4-20 mA se escribe un valor de fallo con hilo roto o cortocircuito; con 0-10 V la rotura no se detecta.
        </li>
        <li><b>Crudo si mala</b>: valor que recibe el PLC cuando la medida es mala; vacío = no escribir.</li>
        <li>
          <b>Escritura</b>: <i>Solo lectura</i> no escribe nunca al PLC; <i>Autorizada</i> escribe cuando, además, se
          habilita la escritura en Conexión PLC. Las dos llaves son a propósito.
        </li>
        <li><b>Mapping activo</b>: desmárcalo para dejar la señal configurada pero sin intercambiar.</li>
      </ul>
      <p className="hint">
        <b>Quitar</b> borra el mapping de la señal (la señal sigue existiendo en la planta).
      </p>
    </>
  );
}

function OpcUaExplorerHelp() {
  return (
    <>
      <p>Navega el servidor OPC UA y enlaza sus variables con las señales del gemelo, sin copiar NodeIds a mano.</p>
      <ol>
        <li>
          Configura antes la <b>URL</b> (y, si hace falta, usuario y seguridad) en <b>Conexión PLC → OPC UA</b> y pulsa{" "}
          <b>Guardar</b>. No hace falta estar conectado: el explorador solo lee.
        </li>
        <li>Despliega el árbol del <b>Servidor</b> (en un S7-1500, las DB suelen estar en <C>Objects → nombre de la CPU → DataBlocksGlobal</C>). <b>Recargar</b> vuelve a leerlo.</li>
        <li>Elige una <b>variable</b>: se ven su NodeId y su tipo. Las carpetas y objetos no se pueden enlazar.</li>
        <li>En «Enlazar con una señal», elige la <b>señal</b> y pulsa <b>Enlazar</b>: se guarda en el mapping con transporte OPC UA, NodeId y tipo.</li>
        <li>Pulsa <b>Comprobar mapping</b>: revisa que cada NodeId del mapping exista, que su tipo encaje y muestra su valor actual.</li>
      </ol>
      <p className="hint">
        Estados típicos: «Formato inválido» (falta <C>ns=..;s=</C>), «No existe» (el NodeId cambió) y «Tipo distinto» (p.
        ej. REAL en el mapping e INT en el PLC). En TIA Portal la variable debe estar marcada como «Accesible desde
        HMI/OPC UA».
      </p>
    </>
  );
}

export type MappingTopic = "inicio" | "signals" | "campos" | "opcua" | "s7";

export const MAPPING_GUIDE: HelpTopic<MappingTopic>[] = [
  { id: "inicio", label: "Primeros pasos", body: <FirstSteps here="mapping" /> },
  { id: "signals", label: "Mapear señales", body: <MappingSteps /> },
  { id: "campos", label: "Campos del mapping", body: <MappingFields /> },
  { id: "opcua", label: "Explorador OPC UA", body: <OpcUaExplorerHelp /> },
  { id: "s7", label: "Explorador S7", body: <S7ExplorerHelp /> },
];

// ───────────────────────────── Simulación ─────────────────────────────

function SimulationSteps() {
  return (
    <>
      <ol>
        <li><b>Cargar planta</b>: lee los equipos y el mapping actuales. Repítelo tras cambiar algo en Equipos.</li>
        <li><b>Iniciar</b> arranca el reloj; <b>Pausar</b>/<b>Reanudar</b> lo detienen y continúan; <b>Paso</b> calcula un solo paso (útil para depurar).</li>
        <li><b>Reiniciar</b> vuelve al estado inicial (t = 0) y descarta los forzados.</li>
        <li>
          <b>Periodo (s)</b> es el paso de cálculo (p. ej. <C>0.1</C>) y <b>Velocidad ×</b> acelera o frena el
          tiempo simulado (<C>1</C> = tiempo real). Pulsa <b>Aplicar</b>.
        </li>
      </ol>
      <p className="hint">
        «atrasos» cuenta los pasos que no dio tiempo a calcular a su hora: si sube, aumenta el periodo o baja la
        velocidad. El gemelo solo lee las órdenes del PLC al calcular un paso: conectado y en pausa, no verás cambios.
      </p>
    </>
  );
}

function SimulationSignals() {
  return (
    <>
      <h4>Órdenes (PLC → gemelo)</h4>
      <ul>
        <li>Sin PLC, dalas a mano: botón 0/1 para las digitales, valor y <b>Enviar</b> para las analógicas.</li>
        <li>Con PLC conectado, la columna <b>Del PLC</b> muestra lo que llega y <b>manda sobre la entrada manual</b>.</li>
      </ul>
      <h4>Señales hacia el PLC (gemelo → PLC)</h4>
      <ul>
        <li>Valor de cada medida y su calidad (buena o mala, con el diagnóstico).</li>
        <li>
          Columna <b>Al PLC</b>: <i>escrita</i> (llega al PLC), <i>vetada</i> (habilita la escritura en Conexión PLC),{" "}
          <i>no autorizada</i> (en Mapping PLC la señal está en «Solo lectura»), <i>error</i> (el PLC la rechazó) o{" "}
          <i>sin enlace</i>. Pasa el ratón por encima para ver el motivo.
        </li>
      </ul>
      <h4>Eventos</h4>
      <ul>
        <li>Lo que ocurre en el proceso (desbordes, cavitación, disparos de protecciones…), el más reciente arriba.</li>
      </ul>
    </>
  );
}

function SimulationForcings() {
  return (
    <>
      <p>Prueba cómo reacciona el programa del PLC ante fallos sin tocar la planta. Solo valen para esta simulación.</p>
      <ul>
        <li><b>Forzar valor</b>: escribe un valor y pulsa <b>Forzar</b> para fijar la lectura de un sensor analógico; <b>Soltar</b> la devuelve al proceso.</li>
        <li><b>Transmisor</b>: <i>congelado</i> deja la lectura fija en su último valor.</li>
        <li><b>Línea</b>: hilo roto o cortocircuito; el PLC recibe el crudo de fallo configurado en el mapping (solo 4-20 mA).</li>
        <li>Digitales: forzar a 1 o a 0, fallos del interruptor (pegado…) y de la línea.</li>
        <li>Las filas alteradas se resaltan; <b>Quitar todos</b> (o <b>Reiniciar</b>) vuelve todo al proceso.</li>
      </ul>
    </>
  );
}

type SimulationTopic = "inicio" | "control" | "senales" | "forzados";

export const SIMULATION_GUIDE: HelpTopic<SimulationTopic>[] = [
  { id: "inicio", label: "Primeros pasos", body: <FirstSteps here="simulacion" /> },
  { id: "control", label: "Controlar la simulación", body: <SimulationSteps /> },
  { id: "senales", label: "Órdenes y señales", body: <SimulationSignals /> },
  { id: "forzados", label: "Forzados y fallos", body: <SimulationForcings /> },
];

// ───────────────────────────── Vista SCADA ─────────────────────────────

function ScadaSteps() {
  return (
    <>
      <p>
        La vista SCADA dibuja los equipos simulados encima del P&ID y los colorea con su estado. Es una pantalla de
        diagnóstico del gemelo: el SCADA de planta sigue siendo WinCC Unified y el control lo hace el PLC.
      </p>
      <ol>
        <li>
          Crea antes los equipos en <b>Equipos</b> (a mano o con <b>Importar…</b> desde el mismo P&ID): el ID del equipo
          debe ser su tag del plano (p. ej. <C>XV-101</C>; también vale <C>XV101</C>).
        </li>
        <li>
          Pulsa <b>Cargar P&ID…</b> y elige el plano. Con un <b>PDF exportado del CAD</b> (con texto), cada equipo se coloca
          solo encima de su tag y el texto se borra del fondo. Si el PDF tiene varias hojas, elige la <b>Página</b>.
        </li>
        <li>
          En <b>✎ Editar</b> (fondo con texto): arrastra los símbolos para ajustar su sitio, coloca los de «Sin colocar» con{" "}
          <b>Colocar</b> y un clic en el plano, cambia su tamaño u ocúltalos. Los cambios se guardan al soltar.
        </li>
        <li>
          <b>Buscador</b> (arriba a la derecha): escribe parte del tag o del nombre. Al pulsar un equipo colocado, el plano
          se acerca y lo marca; si está sin colocar, pasa a Editar para colocarlo con un clic o directamente sobre un texto
          parecido del plano (p. ej. <C>HV-103</C> sobre <C>HV-103A</C>). También encuentra textos del plano que no son
          equipos. <b>Intro</b> elige el primero y <b>Esc</b> borra la búsqueda.
        </li>
        <li>
          En <b>▶ Interactivo</b>: el P&ID queda de fondo, atenuado y <b>sin texto</b>. Pulsa <b>Cargar planta</b> e{" "}
          <b>Iniciar</b> (aquí o en Simulación) y verás los equipos cambiar de color con los valores simulados y, en azul,{" "}
          <b>PLC ▸</b> la orden que les manda el PLC.
        </li>
      </ol>
      <p className="hint">
        «Texto del plano» vuelve a mostrar el texto en modo interactivo. El tamaño de los símbolos y el zoom se ajustan en la
        barra. Todo se guarda en la carpeta de datos (synoptic/).
      </p>
    </>
  );
}

function ScadaColors() {
  return (
    <>
      <ul>
        <li><b>Verde</b>: válvula abierta, motor o compresor en marcha, depósito en rango, sensor con medida buena.</li>
        <li><b>Gris (hueco)</b>: válvula cerrada, máquina parada, contacto en reposo.</li>
        <li><b>Ámbar parpadeando</b>: en movimiento (válvula a medias o en carrera, máquina en rampa).</li>
        <li><b>Ámbar</b>: alarma (LSH/LSL, PSH/PSL, alarma menor del compresor, contacto digital activo).</li>
        <li><b>Rojo parpadeando</b>: fallo o disparo (fault, LSHH/LSLL, alivio abierto).</li>
        <li><b>Magenta</b>: medida mala (hilo roto, cortocircuito, avería del interruptor).</li>
        <li><b>Gris discontinuo</b>: sin datos; carga la planta y da un paso.</li>
      </ul>
      <p>
        Los depósitos se rellenan con el nivel (agua) o la presión respecto a la máxima de trabajo (gas). Las válvulas
        proporcionales muestran su posición en %. Los valores salen en tus unidades preferidas (las de los formularios).
      </p>
      <p className="hint">
        <b>PLC ▸ orden</b> aparece solo si el gemelo leyó esa orden del PLC en el último paso (conexión abierta y señal con
        mapping). Sin PLC, las órdenes se dan a mano en Simulación.
      </p>
    </>
  );
}

function ScadaAi() {
  return (
    <>
      <p>
        <b>No hace falta IA</b> con un PDF exportado del CAD: el texto del PDF ya dice dónde está cada tag. La IA es{" "}
        <b>opcional</b> y solo ayuda con planos <b>escaneados o en imagen</b> (sin texto), para ubicar los tags; aun así
        puedes colocar los equipos a mano arrastrándolos.
      </p>
      <ol>
        <li>Pulsa <b>Cómo configurar la IA</b> en la parte superior de la pestaña.</li>
        <li>Crea una API key en console.anthropic.com → API Keys (el uso se factura en tu cuenta de Anthropic).</li>
        <li>Marca <b>Activar el lector con IA</b>, <b>Guardar ajustes</b>, pega la key y <b>Guardar API key</b>.</li>
        <li>Con el plano cargado, pulsa <b>✨ Ubicar con IA</b>: solo se buscan los equipos sin colocar. Revisa en Editar.</li>
      </ol>
      <p className="hint">
        Son los mismos ajustes y la misma API key que el lector con IA de Equipos → Importar…. El plano sale del equipo
        hacia la API de Anthropic solo al pulsar «Ubicar con IA». En una imagen no se puede borrar el texto: se atenúa.
      </p>
    </>
  );
}

type ScadaTopic = "pasos" | "colores" | "ia";

export const SCADA_GUIDE: HelpTopic<ScadaTopic>[] = [
  { id: "pasos", label: "Montar la vista", body: <ScadaSteps /> },
  { id: "colores", label: "Colores y órdenes", body: <ScadaColors /> },
  { id: "ia", label: "IA (opcional)", body: <ScadaAi /> },
];
