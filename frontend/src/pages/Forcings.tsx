import { useCallback, useEffect, useRef, useState } from "react";
import { api, describeError } from "../api";
import { Empty, Message } from "../components";
import type { ForcingsView, SimSignals } from "../types";
import { UnitInput } from "../UnitInput";
import { quantityOfSI } from "../units";

const LINE_ANALOG = ["none", "open_circuit", "short_circuit", "intermittent"];
const LINE_DIGITAL = ["none", "open_circuit", "short_circuit"];
const LINE_LABEL: Record<string, string> = {
  none: "sin fallo",
  open_circuit: "hilo roto",
  short_circuit: "cortocircuito",
  intermittent: "intermitente",
};
const SWITCH_FAULTS: [string, string][] = [
  ["none", "sin avería"],
  ["stuck_inactive", "bloqueado en reposo"],
  ["stuck_active", "bloqueado activo"],
];
const SIGNAL_LABEL: Record<string, string> = { "4-20mA": "4-20 mA", "0-10V": "0-10 V" };

function fmt(v: number | boolean | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "1" : "0";
  return Math.abs(v) >= 1000 || (Math.abs(v) > 0 && Math.abs(v) < 0.01) ? v.toExponential(3) : v.toFixed(3);
}

/** Forzados y fallos de sensores sobre la simulación en marcha; no tocan la planta guardada. */
export function ForcingsPanel({ loaded, data }: { loaded: boolean; data: SimSignals | null }) {
  const [view, setView] = useState<ForcingsView | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const alive = useRef(true);

  const refresh = useCallback(async () => {
    try {
      const v = await api.forcings();
      if (alive.current) {
        setView(v);
        setError(null);
      }
    } catch (e) {
      if (alive.current) {
        setView(null);
        setError(describeError(e));
      }
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    if (!loaded) {
      setView(null);
      setError(null);
      return () => {
        alive.current = false;
      };
    }
    void refresh();
    const timer = setInterval(() => void refresh(), 1000);
    return () => {
      alive.current = false;
      clearInterval(timer);
    };
  }, [loaded, refresh]);

  async function run(call: () => Promise<ForcingsView>) {
    try {
      setView(await call());
      setError(null);
    } catch (e) {
      setError(describeError(e));
    }
  }

  const draftOf = (id: string) => drafts[id] ?? "";
  const validDraft = (id: string) => draftOf(id).trim() !== "" && Number.isFinite(Number(draftOf(id)));

  return (
    <div className="card forcings">
      <h4>
        Forzados y fallos de sensores (solo en esta simulación){" "}
        {view && view.altered > 0 && <span className="chip warn">{view.altered} activos</span>}{" "}
        <button
          className="btn"
          style={{ marginLeft: 8 }}
          disabled={!view || view.altered === 0}
          onClick={() => void run(api.clearForcings)}
        >
          Quitar todos
        </button>
      </h4>
      {error && loaded && <Message kind="err">{error}</Message>}
      {!loaded && <Empty>Carga la planta para forzar sensores.</Empty>}
      {view && (
        <div className="grid-wrap">
          <table className="grid">
            <thead>
              <tr>
                <th>Sensor</th><th>Tipo</th><th>Lectura</th><th>Forzar valor</th><th>Transmisor</th><th>Línea</th>
              </tr>
            </thead>
            <tbody>
              {view.analog.map((s) => {
                const reading = data?.analog[s.id];
                return (
                  <tr key={s.id} className={s.altered ? "altered" : ""}>
                    <td className="mono" title={s.name}>{s.id}</td>
                    <td className="c">
                      {s.kind}{s.unit ? ` (${s.unit})` : ""}
                      <div className="hint">{SIGNAL_LABEL[s.signal] ?? s.signal}</div>
                    </td>
                    <td className={`c ${reading?.quality === "bad" ? "bad" : ""}`}>
                      {reading?.quality === "bad" ? (reading.diagnostic ?? "mala") : fmt(reading?.value)}
                      {reading?.electrical != null && (
                        <div className="hint">
                          {reading.electrical.toFixed(2)} {reading.electrical_unit}
                          {reading.diagnostic?.endsWith("_undetected") ? " · rotura no detectable" : ""}
                        </div>
                      )}
                    </td>
                    <td className="c">
                      {s.mode === "simulated" && <span className="chip warn">forzado {fmt(s.simulated_value)}</span>}
                      {s.mode === "curve" && <span className="chip">curva</span>}{" "}
                      <UnitInput
                        className="num-in"
                        value={draftOf(s.id)}
                        quantity={quantityOfSI(s.unit)}
                        placeholder="valor"
                        onChange={(v) => setDrafts((p) => ({ ...p, [s.id]: v }))}
                      />{" "}
                      <button
                        className="btn"
                        disabled={!validDraft(s.id)}
                        onClick={() => void run(() => api.forceAnalog(s.id, { simulated_value: Number(draftOf(s.id)) }))}
                      >
                        Forzar
                      </button>{" "}
                      <button
                        className="btn"
                        disabled={s.mode !== "simulated"}
                        onClick={() => void run(() => api.forceAnalog(s.id, { simulated_value: null }))}
                      >
                        Soltar
                      </button>
                    </td>
                    <td className="c">
                      <select value={s.fault} onChange={(e) => void run(() => api.forceAnalog(s.id, { fault: e.target.value }))}>
                        <option value="none">sin fallo</option>
                        <option value="frozen">congelado</option>
                      </select>
                    </td>
                    <td className="c">
                      <select value={s.line_fault} onChange={(e) => void run(() => api.forceAnalog(s.id, { line_fault: e.target.value }))}>
                        {LINE_ANALOG.map((o) => <option key={o} value={o}>{LINE_LABEL[o]}</option>)}
                      </select>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {view.analog.length === 0 && <Empty>La planta no tiene sensores analógicos.</Empty>}
          <table className="grid">
            <thead>
              <tr>
                <th>Sensor digital</th><th>Tipo</th><th>Proceso → bit PLC</th><th>Forzado</th><th>Avería</th><th>Línea</th>
              </tr>
            </thead>
            <tbody>
              {view.digital.map((s) => {
                const reading = data?.digital[s.id];
                const forced = s.forced === null ? "process" : s.forced ? "1" : "0";
                return (
                  <tr key={s.id} className={s.altered ? "altered" : ""}>
                    <td className="mono" title={s.name}>{s.tag ?? s.id}</td>
                    <td className="c">{s.kind}{s.is_operator && s.kind !== "DI" ? " (operador)" : ""}</td>
                    <td className="c" title="condición real del proceso → bit que lee el PLC">
                      {s.is_operator ? "" : `${fmt(reading?.process_condition)} → `}
                      {fmt(reading?.value)}
                    </td>
                    <td className="c">
                      <select
                        value={forced}
                        onChange={(e) =>
                          void run(() =>
                            api.forceDigital(s.id, { forced: e.target.value === "process" ? null : e.target.value === "1" }),
                          )
                        }
                      >
                        <option value="process">{s.is_operator ? "sin forzar (estado inicial)" : "proceso"}</option>
                        <option value="1">forzado a 1 (disparo/pulsado)</option>
                        <option value="0">forzado a 0</option>
                      </select>
                    </td>
                    <td className="c">
                      <select value={s.fault} onChange={(e) => void run(() => api.forceDigital(s.id, { fault: e.target.value }))}>
                        {SWITCH_FAULTS.map(([o, label]) => <option key={o} value={o}>{label}</option>)}
                      </select>
                    </td>
                    <td className="c">
                      <select value={s.line_fault} onChange={(e) => void run(() => api.forceDigital(s.id, { line_fault: e.target.value }))}>
                        {LINE_DIGITAL.map((o) => <option key={o} value={o}>{LINE_LABEL[o]}</option>)}
                      </select>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {view.digital.length === 0 && <Empty>La planta no tiene sensores digitales.</Empty>}
        </div>
      )}
    </div>
  );
}
