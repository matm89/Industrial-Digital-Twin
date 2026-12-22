import { useCallback, useEffect, useState } from "react";
import { address, type AnalogTab } from "./AnalogInputDetail";
import { api, describeError } from "./api";
import { Empty, HeadField, Message, StateIcon, Tabs } from "./components";
import { boolLabels, fieldLabel, optionLabel } from "./labels";
import { MappingEditor } from "./MappingEditor";
import { SensorDialog } from "./SensorDialog";
import type { Schemas } from "./schema";
import type { Issue, Json, Plant, Signal, SignalMapping } from "./types";

const PARAM_KEYS = ["kind", "tag", "initial_state", "contact"];
const SIM_KEYS = ["mode", "forced_value", "fault", "line_fault"];

/** Ficha de una entrada digital de planta: bit con su propio estado, sin equipo medido. */
export function DigitalInputDetail(props: {
  sensorId: string;
  plant: Plant;
  signals: Signal[];
  issues: Issue[];
  schemas: Schemas | null;
  tab: AnalogTab;
  setTab: (t: AnalogTab) => void;
  onChanged: (id?: string) => void | Promise<void>;
}) {
  const sensor = props.plant.digital_sensors.find((s) => s.id === props.sensorId);
  const signal = props.signals.find((s) => s.id === props.sensorId);
  const [mapping, setMapping] = useState<SignalMapping | undefined>();
  const [mappingError, setMappingError] = useState<string | null>(null);
  const [defaultContact, setDefaultContact] = useState<Record<string, string>>({});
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

  useEffect(() => {
    api.digitalSensorKinds()
      .then((k) => setDefaultContact(Object.fromEntries(Object.entries(k).map(([id, i]) => [id, i.default_contact ?? ""]))))
      .catch((e) => setMappingError(describeError(e)));
  }, []);

  if (!sensor) return <Empty>La entrada digital ya no existe.</Empty>;
  const values = sensor as unknown as Record<string, Json | undefined>;
  const own = props.issues.filter((i) => i.path.split(".").includes(props.sensorId));
  const state = own.some((i) => i.severity === "error") ? "bad" : own.length ? "warn" : "ok";
  const contact = optionLabel("contact", sensor.contact ?? defaultContact[sensor.kind] ?? "");
  const mappedAddress = mapping
    ? `${address(mapping).replace("DBB", "DBX").replace(/^MB/, "M")}${mapping.transport === "s7" ? `.${mapping.bit_offset ?? 0}` : ""}`
    : "";

  function show(key: string): string {
    if (key === "contact") return contact;
    const v = values[key];
    if (v === undefined || v === null) return "—";
    if (key === "mode") return v === "forced" ? "forzado" : "sin forzar (estado inicial)";
    if (typeof v === "boolean") return boolLabels(key === "forced_value" ? "initial_state" : key)[v ? 1 : 0];
    return optionLabel(key, String(v));
  }

  const keys = (props.tab === "params" ? PARAM_KEYS : SIM_KEYS).filter(
    (k) => k === "contact" || (values[k] !== undefined && values[k] !== null),
  );

  return (
    <>
      <div className="head-grid">
        <HeadField label="Nombre">{sensor.name}</HeadField>
        <HeadField label="Tipo">Entrada digital · {optionLabel("kind", sensor.kind)}</HeadField>
        <HeadField label="Estado inicial">{show("initial_state")}</HeadField>
        <HeadField label="Contacto">{contact}</HeadField>
        <HeadField label="Estado"><StateIcon state={state} /></HeadField>
        <HeadField label="ID"><span className="mono">{props.sensorId}</span></HeadField>
        <HeadField label="PLC">{mapping ? `BOOL · ${mappedAddress}` : "sin mapping"}</HeadField>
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
              <button className="btn" disabled={!props.schemas} onClick={() => setEditingSensor(true)}>
                {props.tab === "params" ? "Editar parámetros" : "Editar simulación y fallos"}
              </button>
            </div>
            {props.tab === "simulation" && (
              <p className="hint" style={{ margin: "0 10px 6px" }}>
                Para cambiarla en marcha, fuérzala a 1 o a 0 en Simulación → «Forzados y fallos de sensores».
              </p>
            )}
            <div className="grid-wrap">
              <table className="grid">
                <thead><tr><th className="num" /><th>Parámetro</th><th>Valor</th></tr></thead>
                <tbody>
                  {keys.map((k, i) => (
                    <tr key={k}><td className="num">{i + 1}</td><td>{fieldLabel(k)}</td><td>{show(k)}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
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
            {mapping ? (
              <div className="grid-wrap">
                <table className="grid">
                  <thead><tr><th>Concepto</th><th>Valor</th></tr></thead>
                  <tbody>
                    <tr><td>Transporte · dirección</td><td className="mono">{mapping.transport} · {mappedAddress}</td></tr>
                    <tr><td>Polaridad</td><td>{mapping.invert ? "invertida" : "directa"}</td></tr>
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
        {props.tab === "signals" && signal && (
          <div className="grid-wrap">
            <table className="grid">
              <thead><tr><th>Señal</th><th>Sentido</th><th>Tipo</th><th>Descripción</th></tr></thead>
              <tbody>
                <tr>
                  <td className="mono">{signal.id}</td>
                  <td className="c"><span className="chip fb">gemelo → PLC</span></td>
                  <td className="c">BOOL</td>
                  <td>{signal.description}</td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </div>
      {editingSensor && props.schemas && (
        <SensorDialog
          schemas={props.schemas}
          existing={{ digital: true, sensor: values }}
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
