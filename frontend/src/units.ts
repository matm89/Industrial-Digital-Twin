// Unidades de ingeniería: el BE trabaja siempre en SI; el FE convierte al mostrar y al enviar.
// Presiones: las unidades son "absolutas" (no hay conversión manométrica); la etiqueta del campo
// del BE indica si es absoluta o manométrica.

export interface UnitDef {
  id: string;
  label: string;
  toSI: (x: number) => number;
  fromSI: (x: number) => number;
  /** Conversión de una diferencia (sin desplazamiento de cero): offset, ruido, etc. */
  toSIDelta?: (x: number) => number;
  fromSIDelta?: (x: number) => number;
}

export interface Quantity {
  id: string;
  /** Etiqueta de la unidad SI (la primera de `units`). */
  units: UnitDef[];
}

const lin = (id: string, label: string, factor: number): UnitDef => ({
  id,
  label,
  toSI: (x) => x * factor,
  fromSI: (x) => x / factor,
});

export const QUANTITIES: Record<string, Quantity> = {
  pressure: {
    id: "pressure",
    units: [
      lin("Pa", "Pa", 1),
      lin("kPa", "kPa", 1e3),
      lin("bar", "bar", 1e5),
      lin("MPa", "MPa", 1e6),
      lin("psi", "psi", 6894.757293168),
    ],
  },
  length: {
    id: "length",
    units: [lin("m", "m", 1), lin("cm", "cm", 1e-2), lin("mm", "mm", 1e-3), lin("in", "in", 0.0254)],
  },
  area: {
    id: "area",
    units: [lin("m2", "m²", 1), lin("dm2", "dm²", 1e-2), lin("cm2", "cm²", 1e-4), lin("mm2", "mm²", 1e-6)],
  },
  volume: {
    id: "volume",
    units: [lin("m3", "m³", 1), lin("L", "L", 1e-3), lin("mL", "mL", 1e-6)],
  },
  temperature: {
    id: "temperature",
    units: [
      lin("K", "K", 1),
      {
        id: "C",
        label: "°C",
        toSI: (x) => x + 273.15,
        fromSI: (x) => x - 273.15,
        toSIDelta: (x) => x,
        fromSIDelta: (x) => x,
      },
      {
        id: "F",
        label: "°F",
        toSI: (x) => ((x - 32) * 5) / 9 + 273.15,
        fromSI: (x) => ((x - 273.15) * 9) / 5 + 32,
        toSIDelta: (x) => (x * 5) / 9,
        fromSIDelta: (x) => (x * 9) / 5,
      },
    ],
  },
  time: {
    id: "time",
    units: [lin("s", "s", 1), lin("ms", "ms", 1e-3), lin("min", "min", 60), lin("h", "h", 3600)],
  },
  power: {
    id: "power",
    units: [lin("W", "W", 1), lin("kW", "kW", 1e3), lin("MW", "MW", 1e6), lin("hp", "hp", 745.69987158227)],
  },
  mass_flow: {
    id: "mass_flow",
    units: [lin("kg/s", "kg/s", 1), lin("g/s", "g/s", 1e-3), lin("kg/h", "kg/h", 1 / 3600), lin("kg/min", "kg/min", 1 / 60)],
  },
  flow: {
    id: "flow",
    units: [lin("m3/s", "m³/s", 1), lin("m3/h", "m³/h", 1 / 3600), lin("L/s", "L/s", 1e-3), lin("L/min", "L/min", 1e-3 / 60)],
  },
  speed: {
    id: "speed",
    units: [lin("rpm", "rpm", 1), lin("rad/s", "rad/s", 60 / (2 * Math.PI)), lin("Hz", "Hz", 60)],
  },
};

/** Unidad SI (texto del BE) → magnitud. */
const BY_SI: Record<string, string> = {
  Pa: "pressure",
  m: "length",
  m2: "area",
  "m²": "area",
  m3: "volume",
  "m³": "volume",
  K: "temperature",
  s: "time",
  W: "power",
  "kg/s": "mass_flow",
  "m3/s": "flow",
  "m³/s": "flow",
  rpm: "speed",
};

/** Sufijo del nombre de campo del BE → magnitud (`rated_power_w` → potencia). */
const BY_SUFFIX: [string, string][] = [
  ["_kg_s", "mass_flow"],
  ["_rpm", "speed"],
  ["_m2", "area"],
  ["_m3", "volume"],
  ["_pa", "pressure"],
  ["_m", "length"],
  ["_k", "temperature"],
  ["_s", "time"],
  ["_w", "power"],
];

export function quantityOfSI(unit: string | null | undefined): Quantity | undefined {
  const q = unit ? BY_SI[unit] : undefined;
  return q ? QUANTITIES[q] : undefined;
}

export function quantityOfKey(key: string): Quantity | undefined {
  for (const [suffix, q] of BY_SUFFIX) if (key.endsWith(suffix)) return QUANTITIES[q];
  return undefined;
}

// --- unidad preferida por magnitud (recordada en el navegador, opcional) --------------------
const PREF_KEY = "itwin.units";
let prefs: Record<string, string> | null = null;

function loadPrefs(): Record<string, string> {
  if (prefs) return prefs;
  prefs = {};
  try {
    const raw = localStorage.getItem(PREF_KEY);
    if (raw) prefs = JSON.parse(raw) as Record<string, string>;
  } catch {
    /* sin almacenamiento: se usa el SI */
  }
  return prefs;
}

export function preferredUnit(q: Quantity): UnitDef {
  const id = loadPrefs()[q.id];
  return q.units.find((u) => u.id === id) ?? q.units[0];
}

export function setPreferredUnit(q: Quantity, u: UnitDef): void {
  loadPrefs()[q.id] = u.id;
  try {
    localStorage.setItem(PREF_KEY, JSON.stringify(prefs));
  } catch {
    /* ignorado */
  }
}

// --- conversión ------------------------------------------------------------------------------
const clean = (x: number): number => Number(x.toPrecision(12));

export const toSI = (u: UnitDef, x: number, delta = false): number =>
  clean(delta && u.toSIDelta ? u.toSIDelta(x) : u.toSI(x));

export const fromSI = (u: UnitDef, x: number, delta = false): number =>
  clean(delta && u.fromSIDelta ? u.fromSIDelta(x) : u.fromSI(x));

/** Texto de un valor SI mostrado en la unidad `u` (sin ceros sobrantes). */
export const formatIn = (u: UnitDef, si: number, delta = false): string =>
  String(Number(fromSI(u, si, delta).toPrecision(8)));
