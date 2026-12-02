// Textos en español para valores de lista y campos lógicos del backend. Los valores que viajan por la
// API no cambian; solo lo que se muestra. Un valor sin etiqueta se muestra tal cual.
export const OPTION_LABELS: Record<string, Record<string, string>> = {
  actuation: { on_off: "on/off (todo/nada)", modulating: "proporcional" },
  fluid: { water: "agua", air: "aire", h2: "H2" },
  gas: { air: "aire", h2: "H2" },
  fail_position: { open: "abierta", closed: "cerrada", last: "última posición" },
  stop_mode: { ramp: "rampa", immediate: "inmediata" },
};

/** Etiquetas [false, true] de los campos lógicos que se editan con desplegable. */
export const BOOL_LABELS: Record<string, [string, string]> = {
  has_rearm: ["Sin rearme propio (reset_cmd también rearma)", "Con rearme propio (rearm_cmd)"],
  variable_speed: ["Velocidad fija", "Velocidad variable"],
};

export const optionLabel = (key: string, value: string): string => OPTION_LABELS[key]?.[value] ?? value;
export const boolLabels = (key: string): [string, string] => BOOL_LABELS[key] ?? ["No", "Sí"];
