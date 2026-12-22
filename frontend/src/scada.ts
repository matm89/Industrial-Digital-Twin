// Vista SCADA: traduce lo que ya calculó el motor (valores de proceso, señales y órdenes del PLC)
// a un estado de dibujo y un color. No hace cálculos físicos: solo compara valores con umbrales
// de presentación (abierta/cerrada, en marcha/parada) y con los parámetros de la planta.

import type { Component, Plant, Signal, SimSignals, SimState, SynopticItem } from "./types";
import { fromSI, preferredUnit, quantityOfSI } from "./units";

export type VisualState = "on" | "off" | "moving" | "alarm" | "fault" | "bad" | "unknown";

export const STATE_LABEL: Record<VisualState, string> = {
  on: "Abierta / en marcha / activo",
  off: "Cerrada / parada / inactivo",
  moving: "En movimiento (abriendo, cerrando, arrancando, parando)",
  alarm: "Alarma (nivel o presión alta/baja, alarma menor)",
  fault: "Fallo o disparo",
  bad: "Medida mala (fallo de lazo)",
  unknown: "Sin datos: carga la planta y da un paso o inicia la simulación",
};

export interface CommandView {
  id: string;
  suffix: string;
  description: string;
  unit: string | null;
  value: boolean | number | null;
  /** true: el valor viene del PLC; false: no hay orden del PLC (sin conexión o sin mapping). */
  fromPlc: boolean;
}

export interface Visual {
  state: VisualState;
  /** Texto corto con el estado (para el rótulo). */
  status: string;
  /** Valores principales ya en la unidad preferida del usuario. */
  values: string[];
  /** Llenado 0..1 (depósitos: nivel o presión; válvulas: posición; máquinas: velocidad). */
  fill: number | null;
  commands: CommandView[];
  /** Todas las variables de proceso y señales del equipo, para el panel de detalle. */
  details: [string, string][];
}

const SI_OF: Record<string, string> = {
  level: "m",
  pressure: "Pa",
  differential_pressure: "Pa",
  suction_pressure: "Pa",
  discharge_pressure: "Pa",
  flow: "m3/s",
  mass_flow: "kg/s",
  temperature: "K",
};

const LABEL_OF: Record<string, string> = {
  level: "Nivel",
  pressure: "Presión",
  differential_pressure: "ΔP",
  suction_pressure: "P aspiración",
  discharge_pressure: "P descarga",
  flow: "Caudal",
  mass_flow: "Caudal másico",
  temperature: "Temperatura",
  position: "Posición",
  speed_fraction: "Velocidad",
};

/** Valor SI mostrado en la unidad preferida (la que el usuario eligió en los formularios). */
export function showSI(si: number | null | undefined, siUnit: string | null | undefined): string {
  if (si === null || si === undefined || !Number.isFinite(si)) return "—";
  if (siUnit === "fraction") return `${(si * 100).toFixed(0)} %`;
  const q = quantityOfSI(siUnit ?? undefined);
  if (!q) return `${num(si)}${siUnit ? ` ${siUnit}` : ""}`;
  const u = preferredUnit(q);
  return `${num(fromSI(u, si))} ${u.label}`;
}

function num(v: number): string {
  const a = Math.abs(v);
  if (a !== 0 && (a >= 1e5 || a < 1e-3)) return v.toExponential(2);
  return String(Number(v.toPrecision(a >= 100 ? 4 : 3)));
}

function showProcess(key: string, v: number): string {
  if (key === "position" || key === "speed_fraction") return `${(v * 100).toFixed(0)} %`;
  return showSI(v, SI_OF[key]);
}

const pct = (v: number) => `${(v * 100).toFixed(0)} %`;

export interface ScadaData {
  plant: Plant | null;
  signals: Signal[];
  sim: SimState | null;
  data: SimSignals | null;
}

function commandsOf(id: string, d: ScadaData): CommandView[] {
  const fromPlc = d.sim?.stats.plc_commands ?? {};
  return d.signals
    .filter((s) => s.owner_id === id && s.direction === "command")
    .map((s) => ({
      id: s.id,
      suffix: s.id.slice(id.length + 1),
      description: s.description,
      unit: s.unit ?? null,
      value: s.id in fromPlc ? fromPlc[s.id] : null,
      fromPlc: s.id in fromPlc,
    }));
}

function param(c: Component | undefined, key: string): number | null {
  const v = c?.[key];
  return typeof v === "number" ? v : null;
}

/** Estado de dibujo de un equipo del sinóptico. */
export function visualOf(item: SynopticItem, d: ScadaData): Visual {
  const id = item.target;
  const sig = d.data?.signals ?? {};
  const proc = d.data?.process[id];
  const commands = commandsOf(id, d);
  const details: [string, string][] = [];
  if (proc) for (const [k, v] of Object.entries(proc)) details.push([LABEL_OF[k] ?? k, showProcess(k, v)]);
  for (const s of d.signals) {
    if (s.owner_id === id && s.direction === "feedback" && s.id in sig) {
      const v = sig[s.id];
      details.push([s.id.slice(id.length + 1), typeof v === "boolean" ? (v ? "1" : "0") : showSI(v, s.unit)]);
    }
  }
  const empty: Visual = { state: "unknown", status: "sin datos", values: [], fill: null, commands, details };
  const comp = d.plant?.components.find((c) => c.id === id);
  const on = (suffix: string) => sig[`${id}.${suffix}`] === true;

  switch (item.kind) {
    case "valve": {
      if (!proc) return empty;
      const pos = proc.position ?? 0;
      const state: VisualState = pos >= 0.99 ? "on" : pos <= 0.01 ? "off" : "moving";
      const status = state === "on" ? "abierta" : state === "off" ? "cerrada" : `${pct(pos)}`;
      const flowKey = "flow" in proc ? "flow" : "mass_flow";
      return { state, status, values: [pct(pos), showProcess(flowKey, proc[flowKey] ?? 0)], fill: pos, commands, details };
    }
    case "motor":
    case "compressor": {
      if (!proc) return empty;
      const speed = proc.speed_fraction ?? 0;
      let state: VisualState = speed >= 0.99 ? "on" : speed <= 0.01 ? "off" : "moving";
      if (on("alarm")) state = "alarm";
      if (on("fault")) state = "fault";
      const status = { on: "en marcha", off: "parado", moving: "rampa", alarm: "alarma", fault: "disparo" }[state as string] ?? "";
      const values = [pct(speed)];
      if (item.kind === "compressor") values.push(showProcess("discharge_pressure", proc.discharge_pressure ?? 0));
      return { state, status, values, fill: speed, commands, details };
    }
    case "water_tank": {
      if (!proc) return empty;
      const level = proc.level ?? 0;
      const height = param(comp, "height_m");
      let state: VisualState = "on";
      let status = "normal";
      if (on("lsh") || on("lsl")) [state, status] = ["alarm", on("lsh") ? "nivel alto" : "nivel bajo"];
      if (on("lshh") || on("lsll")) [state, status] = ["fault", on("lshh") ? "nivel muy alto" : "nivel muy bajo"];
      return { state, status, values: [showProcess("level", level)], fill: height ? level / height : null, commands, details };
    }
    case "gas_tank": {
      if (!proc) return empty;
      const p = proc.pressure ?? 0;
      const mwp = param(comp, "max_working_pressure_pa");
      const relief = param(comp, "relief_set_pa");
      let state: VisualState = "on";
      let status = "normal";
      if (on("psh") || on("psl")) [state, status] = ["alarm", on("psh") ? "presión alta" : "presión baja"];
      if (relief !== null && p >= relief) [state, status] = ["fault", "alivio abierto"];
      return { state, status, values: [showProcess("pressure", p)], fill: mwp ? p / mwp : null, commands, details };
    }
    case "sensor": {
      const r = d.data?.analog[id];
      if (!r) return empty;
      const unit = d.signals.find((s) => s.owner_id === id && s.direction === "feedback")?.unit ?? null;
      const bad = r.quality === "bad";
      const value = typeof r.value === "number" ? showSI(r.value, unit) : "—";
      const details2: [string, string][] = [["Valor", value], ["Calidad", bad ? r.diagnostic ?? "mala" : "buena"]];
      if (r.electrical != null) details2.push(["Señal", `${r.electrical.toFixed(2)} ${r.electrical_unit ?? ""}`]);
      return { state: bad ? "bad" : "on", status: bad ? "medida mala" : "", values: [value], fill: null, commands, details: details2 };
    }
    case "digital_sensor": {
      const r = d.data?.digital[id];
      if (!r) return empty;
      const active = r.value === true;
      const details2: [string, string][] = [["Contacto", active ? "1" : "0"]];
      if (r.fault && r.fault !== "none") details2.push(["Avería", r.fault]);
      return {
        // Una entrada genérica activa no es una alarma: solo está a 1.
        state: r.fault && r.fault !== "none" ? "bad" : active ? (item.subkind === "DI" ? "on" : "alarm") : "off",
        status: active ? "activo" : "reposo",
        values: [active ? "1" : "0"],
        fill: null,
        commands,
        details: details2,
      };
    }
  }
  return empty;
}

/** Texto de una orden: «open_cmd = 1» o «speed_sp = 75 %». */
export function commandValue(c: CommandView): string {
  if (c.value === null) return "—";
  if (typeof c.value === "boolean") return c.value ? "1" : "0";
  return c.unit === "fraction" ? pct(c.value) : showSI(c.value, c.unit);
}

export function commandText(c: CommandView): string {
  return `${c.suffix} = ${commandValue(c)}`;
}
