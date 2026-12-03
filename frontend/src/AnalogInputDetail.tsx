import { useCallback, useEffect, useState } from "react";
import { api, describeError } from "./api";
import { Empty, HeadField, Message, StateIcon, Tabs } from "./components";
import { optionLabel } from "./labels";
import { MappingEditor } from "./MappingEditor";
import { SensorDialog } from "./SensorDialog";
import type { Schemas } from "./schema";
import type { Issue, Json, Plant, Signal, SignalMapping } from "./types";

export type AnalogTab = "params" | "plc" | "simulation" | "signals";
type Obj = Record<string, Json | undefined>;

// Qué campos del transmisor van en cada pestaña.
const PARAM_KEYS = [
  "tag", "kind", "target", "port", "source_variable", "gain", "bias", "unit_label", "mount_height_m",
  "signal", "range_min", "range_max", "offset", "noise_std", "time_constant_s",
];
const SIM_KEYS = [
  "mode", "simulated_value", "curve", "fault", "line_fault", "intermittent_period_s",
  "intermittent_open_fraction",
];

function show(key: string, value: Json | undefined): string {
  if (value === undefined || value === null) return "—";
  if (typeof value === "string") return optionLabel(key, value);
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function address(m: SignalMapping): string {
  if (m.transport === "opcua") return m.node_id ?? "";
  if (m.transport === "plcsim") return m.symbol ?? "";
  return m.area === "DB" ? `DB${m.db_number}.DBB${m.byte_offset}` : `MB${m.byte_offset}`;
}

/** Ficha de una entrada analógica de planta: la instrumentación que lee el PLC. */
export function AnalogInputDetail(props: {
  sensorId: string;
  plant: Plant;
  signals: Signal[];
  issues: Issue[];
  schemas: Schemas | null;
  tab: AnalogTab;
  setTab: (t: AnalogTab) => void;
  onOpenComponent: (id: string) => void;
  onChanged: (id?: string) => void | Promise<void>;
}) {
  const { plant, signals, issues } = props;
  const sensor = plant.sensors.find((s) => s.id === props.sensorId) as unknown as Obj | undefined;
  const target = plant.components.find((c) => c.id === sensor?.target);
  const signal = signals.find((s) => s.id === props.sensorId);
  const [mapping, setMapping] = useState<SignalMapping | undefined>();
  const [mappingError, setMappingError] = useState<string | null>(null);
  const [editingSensor, setEditingSensor] = useState(false);
  const [editingPlc, setEditingPlc] = useState(false);

  const loadMapping = useCallback(async () => {
    try {
      const view = await api.mapping();
      setMapping(view.mapping.mappings.find((m) => m.signal_id === props.sensorId));
      setMappingError(null);
    } catch (e) {
      setMappingError(describeError(e));
    }
  }, [props.sensorId]);

  useEffect(() => {
    void loadMapping();
  }, [loadMapping]);

  if (!sensor) return <Empty>La entrada analógica ya no existe.</Empty>;
  const own = issues.filter((i) => i.path.split(".").includes(props.sensorId));
  const state = own.some((i) => i.severity === "error") ? "bad" : own.length ? "warn" : "ok";
  const unit = signal?.unit ?? "";
  const rows = (keys: string[]) => keys.filter((k) => sensor[k] !== undefined && sensor[k] !== null);
  const ai = mapping?.analog_input;

  const table = (keys: string[]) => (
    <div className="grid-wrap">
      <table className="grid">
        <thead><tr><th className="num" /><th>Parámetro</th><th>Valor</th></tr></thead>
        <tbody>
          {rows(keys).map((k, i) => (
            <tr key={k}>
              <td className="num">{i + 1}</td>
              <td className="mono">{k}</td>
              <td>
                {k === "target" && target ? (
                  <a href="#" onClick={(e) => { e.preventDefault(); props.onOpenComponent(target.id); }}>
                    {target.name} ({target.id})
                  </a>
                ) : (
                  show(k, sensor[k])
                )}
                {["range_min", "range_max", "simulated_value", "offset", "noise_std"].includes(k) && unit ? ` ${unit}` : ""}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );

  return (
    <>
      <div className="head-grid">
        <HeadField label="Nombre">{String(sensor.name)}</HeadField>
        <HeadField label="Tipo">Entrada analógica · {optionLabel("kind", String(sensor.kind))}</HeadField>
        <HeadField label="Mide">
          {target ? (
            <a href="#" onClick={(e) => { e.preventDefault(); props.onOpenComponent(target.id); }}>
              {target.name} ({target.id})
            </a>
          ) : String(sensor.target ?? "—")}
        </HeadField>
        <HeadField label="Señal">{optionLabel("signal", String(sensor.signal))}</HeadField>
        <HeadField label="Estado"><StateIcon state={state} /></HeadField>
        <HeadField label="ID"><span className="mono">{props.sensorId}</span></HeadField>
        <HeadField label="Escala">{String(sensor.range_min)} … {String(sensor.range_max)} {unit}</HeadField>
        <HeadField label="PLC">{mapping ? `${mapping.plc_type} · ${address(mapping)}` : "sin mapping"}</HeadField>
        <HeadField label="Modo">{optionLabel("mode", String(sensor.mode))}</HeadField>
      </div>
      {own.map((i, n) => (
        <Message key={n} kind={i.severity === "error" ? "err" : "warnmsg"}>{i.message}</Message>
      ))}
      <Tabs
        tabs={[
          { id: "params", label: "Parámetros" },
          { id: "plc", label: "PLC" },
          { id: "simulation", label: "Simulación" },
          { id: "signals", label: "Señales" },
        ]}
        active={props.tab}
        onChange={props.setTab}
      />
      <div className="tab-body">
        {(props.tab === "params" || props.tab === "simulation") && (
          <>
            <div className="tab-actions">
              <button className="btn" disabled={!props.schemas || !target} onClick={() => setEditingSensor(true)}>
                {props.tab === "params" ? "Editar parámetros" : "Editar simulación y fallos"}
              </button>
            </div>
            {table(props.tab === "params" ? PARAM_KEYS : SIM_KEYS)}
          </>
        )}
        {props.tab === "plc" && (
          <>
            {mappingError && <Message kind="err">{mappingError}</Message>}
            <div className="tab-actions">
              <button className="btn" disabled={!signal} onClick={() => setEditingPlc(true)}>
                {mapping ? "Editar PLC" : "Configurar PLC"}
              </button>
            </div>
            <p className="hint" style={{ margin: "0 10px 6px" }}>
              Crudo de la escala y valor que recibe el PLC con el hilo roto o en cortocircuito (solo 4-20 mA;
              con 0-10 V el PLC lee el inicio de escala). La dirección también se ve en Mapping PLC.
            </p>
            {mapping ? (
              <div className="grid-wrap">
                <table className="grid">
                  <thead><tr><th>Concepto</th><th>Valor</th></tr></thead>
                  <tbody>
                    <tr><td>Transporte · dirección</td><td className="mono">{mapping.transport} · {address(mapping)}</td></tr>
                    <tr><td>Tipo PLC</td><td>{mapping.plc_type}</td></tr>
                    <tr>
                      <td>Escala ↔ crudo</td>
                      <td className="mono">
                        {String(sensor.range_min)} … {String(sensor.range_max)} {unit} ↔{" "}
                        {ai ? `${ai.raw_min} … ${ai.raw_max}` : mapping.plc_type === "REAL" ? "mismo valor (REAL)" : "—"}
                      </td>
                    </tr>
                    <tr><td>Hilo roto</td><td className="mono">{ai?.open_circuit_raw ?? "no escribe"}</td></tr>
                    <tr><td>Cortocircuito</td><td className="mono">{ai?.short_circuit_raw ?? "no escribe"}</td></tr>
                    <tr><td>Escritura</td><td>{mapping.access === "write_allowed" ? "autorizada" : "solo lectura"}</td></tr>
                    <tr><td>Activo</td><td>{mapping.enabled === false ? "no" : "sí"}</td></tr>
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>Esta entrada aún no tiene mapping al PLC.</Empty>
            )}
          </>
        )}
        {props.tab === "signals" && (
          <div className="grid-wrap">
            <table className="grid">
              <thead><tr><th>Señal</th><th>Sentido</th><th>Tipo</th><th>Unidad</th><th>Descripción</th></tr></thead>
              <tbody>
                {signal && (
                  <tr>
                    <td className="mono">{signal.id}</td>
                    <td className="c"><span className="chip fb">gemelo → PLC</span></td>
                    <td className="c">REAL</td>
                    <td className="c">{signal.unit ?? ""}</td>
                    <td>{signal.description}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {editingSensor && props.schemas && target && (
        <SensorDialog
          component={target}
          schemas={props.schemas}
          existing={{ digital: false, sensor }}
          onClose={() => setEditingSensor(false)}
          onDone={async (id) => {
            setEditingSensor(false);
            await props.onChanged(id);
          }}
        />
      )}
      {editingPlc && signal && (
        <MappingEditor
          signal={signal}
          current={mapping}
          editAnalogInput
          onClose={() => setEditingPlc(false)}
          onSaved={async () => {
            setEditingPlc(false);
            await loadMapping();
            await props.onChanged(props.sensorId);
          }}
        />
      )}
    </>
  );
}
