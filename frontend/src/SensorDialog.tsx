import { useEffect, useMemo, useState } from "react";
import { api, describeError } from "./api";
import { Filter, Message, Modal } from "./components";
import { SchemaForm } from "./SchemaForm";
import {
  fieldsOf,
  fromDraft,
  toDraft,
  type Draft,
  type Field,
  type Schemas,
} from "./schema";
import type { Component, Json, SensorKindInfo } from "./types";

type Obj = Record<string, Json | undefined>;

/** Campos de cada tipo de sensor que tienen sentido para el equipo y el modo elegidos. */
function visibleKeys(digital: boolean, kind: string, comp: Component | undefined, d: Draft): string[] {
  const pressureOnCompressor = comp?.kind === "compressor" && ["PT", "PSH", "PSL"].includes(kind);
  if (digital && !comp) {
    return [
      "id", "name", "tag", "kind", "initial_state", "contact", "mode",
      ...(d.mode === "forced" ? ["forced_value"] : []),
      "fault", "line_fault",
    ];
  }
  if (digital) {
    return [
      "id", "name", "tag", "kind",
      ...(pressureOnCompressor ? ["port"] : []),
      "setpoint", "hysteresis", "contact", "mode",
      ...(d.mode === "forced" ? ["forced_value"] : []),
      "fault", "line_fault",
    ];
  }
  return [
    "id", "name", "kind",
    ...(pressureOnCompressor ? ["port"] : []),
    ...(kind === "AI" ? (comp ? ["source_variable", "gain", "bias", "unit_label"] : ["unit_label"]) : []),
    ...(kind === "UT" ? ["mount_height_m"] : []),
    "signal", "range_min", "range_max", "offset", "noise_std", "time_constant_s", "fault", "mode",
    ...(d.mode === "simulated" ? ["simulated_value"] : []),
    ...(d.mode === "curve" ? ["curve"] : []),
    "line_fault",
    ...(d.line_fault === "intermittent" ? ["intermittent_period_s", "intermittent_open_fraction"] : []),
  ];
}

function fluidOf(c: Component | undefined): string | undefined {
  if (!c) return undefined;
  if (c.kind === "water_tank") return "water";
  return (c.gas ?? c.fluid ?? c.fluid_type) as string | undefined;
}

export function SensorDialog(props: {
  /** Equipo medido; sin él es una entrada de planta (analógica con valor simulado o digital con estado propio). */
  component?: Component;
  existing?: { digital: boolean; sensor: Obj };
  schemas: Schemas;
  onClose: () => void;
  /** id del sensor guardado; undefined si se eliminó. */
  onDone: (id?: string) => void | Promise<void>;
}) {
  const { component: comp, existing, schemas } = props;
  const [digital, setDigital] = useState(existing?.digital ?? false);
  const [kinds, setKinds] = useState<{ a: Record<string, SensorKindInfo>; d: Record<string, SensorKindInfo> }>();
  const [vars, setVars] = useState<Record<string, string[]>>({});
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    Promise.all([api.sensorKinds(), api.digitalSensorKinds(), api.processVariables()])
      .then(([a, d, v]) => {
        setKinds({ a, d });
        setVars(v);
      })
      .catch((e) => setError(describeError(e)));
  }, []);

  const allFields: Field[] = useMemo(
    () => fieldsOf(schemas[digital ? "DigitalSensor" : "Sensor"], schemas),
    [schemas, digital],
  );

  const allowed = useMemo(() => {
    if (!kinds) return [];
    const fluid = fluidOf(comp);
    return Object.entries(digital ? kinds.d : kinds.a)
      // Sin equipo: solo los tipos que admiten ser entrada de planta (UT o un presostato no).
      .filter(([, i]) => (comp ? i.targets.includes(comp.kind) : i.plant_input))
      .filter(([, i]) => !i.fluids || !fluid || i.fluids.includes(fluid))
      .map(([k]) => k);
  }, [kinds, digital, comp]);

  const [draft, setDraft] = useState<Draft>({});
  const [ready, setReady] = useState(false);

  // Borrador inicial: el sensor existente o valores por defecto del esquema.
  useEffect(() => {
    if (!allFields.length) return;
    setDraft((prev) => {
      if (ready && Object.keys(prev).length) return prev;
      const fresh = { mode: comp ? "process" : "simulated", line_fault: "none" };
      return toDraft(existing && existing.digital === digital ? existing.sensor : fresh, allFields);
    });
    setReady(true);
  }, [allFields, existing, digital, ready]);

  useEffect(() => {
    if (!existing && ready && allowed.length && !allowed.includes(String(draft.kind))) {
      setDraft((d) => ({ ...d, kind: allowed[0] }));
    }
  }, [allowed, draft.kind, existing, ready]);

  function switchDigital(next: boolean) {
    setDigital(next);
    setReady(false);
    setDraft({});
  }

  function change(key: string, value: string | boolean) {
    setDraft((d) => {
      const next = { ...d, [key]: value };
      if (key === "mode" && value === "curve" && !String(d.curve ?? "").trim()) {
        const lo = Number(d.range_min);
        const hi = Number(d.range_max);
        if (Number.isFinite(lo) && Number.isFinite(hi) && hi > lo) {
          next.curve = JSON.stringify(
            { start_value: lo, end_value: hi, rate_per_s: (hi - lo) / 60, on_end: "hold", on_stop: "hold" },
            null,
            2,
          );
        }
      }
      return next;
    });
  }

  const kind = String(draft.kind ?? "");
  const keys = visibleKeys(digital, kind, comp, draft);
  const fields = keys
    .map((k) => allFields.find((f) => f.key === k))
    .filter((f): f is Field => f !== undefined);
  const kindInfo = (digital ? kinds?.d : kinds?.a)?.[kind];
  const fluid = fluidOf(comp);
  // Con gas, los flujostatos vigilan el caudal másico (kg/s) en lugar del volumétrico.
  const kindUnit =
    kindInfo?.gas_unit && fluid && fluid !== "water" ? kindInfo.gas_unit : kindInfo?.unit ?? "";
  // Escala, offset, ruido, valor forzado y umbrales van en la unidad SI del tipo de sensor.
  const sensorUnits = useMemo((): Record<string, { si: string; delta?: boolean }> | undefined => {
    const si = kindUnit;
    if (!si) return undefined;
    if (digital) return { setpoint: { si }, hysteresis: { si, delta: true } };
    return {
      range_min: { si },
      range_max: { si },
      simulated_value: { si },
      offset: { si, delta: true },
      noise_std: { si, delta: true },
    };
  }, [digital, kindUnit]);
  const options: Record<string, string[]> = { kind: allowed, port: ["suction", "discharge"] };
  if (kind === "AI" && comp) options.source_variable = vars[comp.kind] ?? [];
  // Una entrada de planta no mide ningún equipo: su valor de proceso es siempre simulado.
  if (!comp && !digital) options.mode = ["simulated", "curve"];

  async function submit() {
    const { value, errors } = fromDraft(draft, fields);
    if (errors.length) {
      setError(errors.join("; "));
      return;
    }
    const body: Record<string, Json> = { ...value, ...(comp ? { target: comp.id } : {}) };
    try {
      if (existing && existing.digital === digital) await api.updateSensor(digital, body);
      else await api.createSensor(digital, body);
      await props.onDone(String(body.id));
    } catch (e) {
      setError(describeError(e));
    }
  }

  async function remove() {
    if (!existing) return;
    try {
      await api.deleteSensor(existing.digital, String(existing.sensor.id));
      await props.onDone();
    } catch (e) {
      setError(describeError(e));
    }
  }

  return (
    <Modal
      title={
        existing
          ? `${comp ? "Sensor" : existing.digital ? "Entrada digital" : "Entrada analógica"} ${String(existing.sensor.id)}`
          : `Nuevo sensor en ${comp?.id ?? ""}`
      }
      onClose={props.onClose}
      footer={
        <>
          {existing && comp && (
            <button
              className="btn danger"
              style={{ marginRight: "auto" }}
              onClick={() => (confirmDelete ? void remove() : setConfirmDelete(true))}
            >
              {confirmDelete ? "Confirmar eliminación" : "Eliminar"}
            </button>
          )}
          <button className="btn" onClick={props.onClose}>Cancelar</button>
          <button className="btn primary" onClick={() => void submit()} disabled={!ready || allowed.length === 0}>
            Guardar
          </button>
        </>
      }
    >
      {error && <Message kind="err">{error}</Message>}
      {!existing && (
        <Filter label="Clase">
          <select value={digital ? "digital" : "analog"} onChange={(e) => switchDigital(e.target.value === "digital")}>
            <option value="analog">Entrada analógica (transmisor)</option>
            <option value="digital">Digital (interruptor)</option>
          </select>
        </Filter>
      )}
      {kinds && allowed.length === 0 && (
        <Message kind="warnmsg">Este equipo no admite sensores de esta clase.</Message>
      )}
      {kindInfo && (
        <p className="hint" style={{ marginTop: 0 }}>
          {kindInfo.description}
          {kindUnit ? ` · unidad SI: ${kindUnit}` : ""}
        </p>
      )}
      {ready && (
        <SchemaForm
          fields={fields}
          draft={draft}
          onChange={change}
          options={options}
          locked={existing ? ["id", "kind"] : []}
          units={sensorUnits}
        />
      )}
    </Modal>
  );
}
