import { useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Modal, Tabs } from "./components";

/** Un apartado de una guía «Cómo configurar»: pestaña del diálogo y su contenido. */
export interface HelpTopic<T extends string = string> {
  id: T;
  label: string;
  body: ReactNode;
}

/** Código en línea dentro de una guía. */
export const C = ({ children }: { children: ReactNode }) => <code>{children}</code>;

/** Diálogo de ayuda con apartados en pestañas (mismo aspecto en todas las pantallas). */
export function HelpDialog<T extends string>(props: {
  title: string;
  topics: HelpTopic<T>[];
  initial?: T;
  onClose: () => void;
}) {
  const [topic, setTopic] = useState<T>(props.initial ?? props.topics[0].id);
  const current = props.topics.find((t) => t.id === topic) ?? props.topics[0];
  return (
    <Modal
      wide
      title={props.title}
      onClose={props.onClose}
      footer={<button className="btn primary" onClick={props.onClose}>Cerrar</button>}
    >
      <div className="help">
        <Tabs tabs={props.topics.map(({ id, label }) => ({ id, label }))} active={current.id} onChange={setTopic} />
        <div className="help-body">{current.body}</div>
      </div>
    </Modal>
  );
}

/** Botón «ⓘ Cómo configurar» que abre la guía de la pantalla. */
export function HelpButton<T extends string>(props: {
  title: string;
  topics: HelpTopic<T>[];
  initial?: T;
  tooltip?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="btn help-btn" title={props.tooltip ?? "Guía paso a paso de esta pantalla"} onClick={() => setOpen(true)}>
        ⓘ Cómo configurar
      </button>
      {/* portal: el botón vive en títulos con estilo propio (color, negrita) que no deben heredarse */}
      {open &&
        createPortal(
          <HelpDialog title={props.title} topics={props.topics} initial={props.initial} onClose={() => setOpen(false)} />,
          document.body,
        )}
    </>
  );
}

/** Recorrido común a todas las guías: el orden en que se configura la app la primera vez. */
export function FirstSteps({ here }: { here: "equipos" | "mapping" | "plc" | "simulacion" }) {
  const mark = (id: typeof here) => (id === here ? " (estás aquí)" : "");
  return (
    <>
      <p>
        El gemelo simula el proceso (depósitos, bombas, válvulas, tuberías…) y lo intercambia con el PLC, que sigue
        mandando: control, secuencias, enclavamientos y seguridad. La primera vez, sigue las pestañas de la barra
        superior de izquierda a derecha:
      </p>
      <ol>
        <li>
          <b>Equipos</b>{mark("equipos")}: crea los equipos de la planta (con «+» desde plantilla o con{" "}
          <b>Importar…</b> desde un listado o un P&ID), ajusta sus parámetros, añade sensores y conéctalos entre sí.
        </li>
        <li>
          <b>Mapping PLC</b>{mark("mapping")}: asigna a cada señal su dirección en el PLC (S7comm, OPC UA o PLCSIM).
          Los exploradores OPC UA y S7 te ayudan a elegirla sin escribirla a mano.
        </li>
        <li>
          <b>Conexión PLC</b>{mark("plc")}: rellena los datos de cada transporte, guarda y conecta.
        </li>
        <li>
          <b>Simulación</b>{mark("simulacion")}: carga la planta, inicia y comprueba que llegan las órdenes del PLC. Solo
          entonces, con autorización, habilita la escritura en Conexión PLC.
        </li>
      </ol>
      <p className="hint">
        Puedes probar la planta sin PLC: en Simulación las órdenes se dan a mano. Cada pantalla tiene su botón{" "}
        <b>ⓘ Cómo configurar</b> con los detalles. Usa siempre un PLC de pruebas o PLCSIM en una red aislada.
      </p>
    </>
  );
}
