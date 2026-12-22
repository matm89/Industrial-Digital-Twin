// Textos en español para valores de lista y campos lógicos del backend. Los valores que viajan por la
// API no cambian; solo lo que se muestra. Un valor sin etiqueta se muestra tal cual.
export const OPTION_LABELS: Record<string, Record<string, string>> = {
  actuation: { on_off: "on/off (todo/nada)", modulating: "proporcional" },
  fluid: { water: "agua", air: "aire", h2: "H2" },
  gas: { air: "aire", h2: "H2" },
  fail_position: { open: "abierta", closed: "cerrada", last: "última posición" },
  // Tipo de sensor (nombre en lugar de la sigla ISA, que va en el tooltip de la tabla)
  kind: {
    LT: "Nivel",
    PT: "Presión",
    TT: "Temperatura",
    FT: "Caudal volumétrico (líquidos)",
    MFT: "Caudal másico (gases)",
    ZT: "Posición de válvula",
    ST: "Velocidad",
    UT: "Nivel por ultrasonidos",
    AI: "Entrada analógica genérica",
    PDT: "Presión diferencial",
    PSH: "Presostato de alta",
    PSL: "Presostato de baja",
    FSH: "Flujostato de alto caudal",
    FSL: "Flujostato de bajo caudal",
    LSH: "Interruptor de nivel alto",
    LSL: "Interruptor de nivel bajo",
    TSH: "Termostato de alta",
    TSL: "Termostato de baja",
    PB: "Pulsador",
    SS: "Selector",
    ES: "Seta de emergencia",
    DI: "Entrada digital genérica",
  },
  contact: { NO: "NA (1 al activarse)", NC: "NC (0 al activarse)" },
  stop_mode: { ramp: "rampa", immediate: "inmediata" },
  signal: { "4-20mA": "4-20 mA", "0-10V": "0-10 V" },
  fault: {
    none: "sin avería",
    frozen: "congelado",
    stuck_inactive: "bloqueado en reposo (no conmuta)",
    stuck_active: "bloqueado activo (disparado)",
  },
  line_fault: {
    none: "sin fallo",
    open_circuit: "hilo roto",
    short_circuit: "cortocircuito",
    intermittent: "intermitente",
  },
};

/** Etiquetas [false, true] de los campos lógicos que se editan con desplegable. */
export const BOOL_LABELS: Record<string, [string, string]> = {
  initial_state: ["En reposo", "Activada"],
  has_rearm: ["Sin rearme propio (reset_cmd también rearma)", "Con rearme propio (rearm_cmd)"],
  variable_speed: ["Velocidad fija", "Velocidad variable"],
};

export const optionLabel = (key: string, value: string): string => OPTION_LABELS[key]?.[value] ?? value;
export const boolLabels = (key: string): [string, string] => BOOL_LABELS[key] ?? ["No", "Sí"];

/** Nombre visible de un parámetro (por defecto, el nombre del campo de la API). */
export const FIELD_LABELS: Record<string, string> = {
  kind: "Tipo",
  signal: "Señal",
  fault: "Avería",
  line_fault: "Fallo de línea",
  initial_state: "Estado inicial",
  contact: "Contacto",
};
export const fieldLabel = (key: string): string => FIELD_LABELS[key] ?? key;
