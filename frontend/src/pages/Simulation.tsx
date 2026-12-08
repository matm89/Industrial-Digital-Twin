import { useCallback, useEffect, useRef, useState } from "react";
import { api, describeError } from "../api";
import { Empty, Message } from "../components";
import { HelpButton } from "../help";
import { ForcingsPanel } from "./Forcings";
import { SIMULATION_GUIDE } from "./Guides";
import type { PlcStatus, Signal, SimEvent, SimSignals, SimState } from "../types";
import { UnitInput } from "../UnitInput";
import { quantityOfSI } from "../units";

const STATUS: Record<SimState["status"], string> = {
  unloaded: "Sin modelo",
  idle: "Preparada",
  running: "En marcha",
  paused: "En pausa",
  faulted: "Con fallo",
};

// estado de escritura al PLC de una señal → [texto, clase del chip, explicación]
const WRITE: Record<string, [string, string, string]> = {
  written: ["escrita", "running", "El gemelo la escribió en el PLC en el último ciclo"],
  writes_disabled: ["vetada", "paused", "Escritura al PLC vetada: habilítala en Conexión PLC (se veta sola al conectar)"],
  not_authorized: ["no autorizada", "paused", "En Mapping PLC esta señal tiene Escritura «Solo lectura»: ponla en «Autorizada»"],
  no_value: ["sin valor", "", "El motor no dio valor para esta señal"],
  bad_quality: ["medida mala", "paused", "Medida mala sin valor crudo de fallo: no se escribe"],
  write_failed: ["error", "faulted", "El PLC/servidor rechazó la escritura"],
  comm_lost: ["sin enlace", "faulted", "Se perdió la comunicación con el PLC"],
};

function fmt(v: number | boolean | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "1" : "0";
  return Math.abs(v) >= 1000 || (Math.abs(v) > 0 && Math.abs(v) < 0.01) ? v.toExponential(3) : v.toFixed(3);
}

export function SimulationPage() {
  const [state, setState] = useState<SimState | null>(null);
  const [plc, setPlc] = useState<PlcStatus | null>(null);
  const [data, setData] = useState<SimSignals | null>(null);
  const [events, setEvents] = useState<SimEvent[]>([]);
  const [commands, setCommands] = useState<Signal[]>([]);
  const [sent, setSent] = useState<Record<string, boolean | number>>({});
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [tick, setTick] = useState("0.1");
  const [speed, setSpeed] = useState("1");
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const alive = useRef(true);

  const poll = useCallback(async () => {
    try {
      const [s, p] = await Promise.all([api.sim(), api.plc().catch(() => null)]);
      if (!alive.current) return;
      setState(s);
      setPlc(p);
      if (s.stats.steps > 0) {
        const [d, e] = await Promise.all([api.simSignals(), api.simEvents()]);
        if (alive.current) {
          setData(d);
          setEvents(e);
        }
      } else {
        setData(null);
      }
    } catch (e) {
      if (alive.current) setError(describeError(e));
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    api.signals().then((s) => setCommands(s.filter((x) => x.direction === "command"))).catch(() => undefined);
    void poll();
    const timer = setInterval(() => void poll(), 500);
    return () => {
      alive.current = false;
      clearInterval(timer);
    };
  }, [poll]);

  useEffect(() => {
    if (state) {
      setTick((t) => (document.activeElement?.id === "tick" ? t : String(state.config.tick_s)));
      setSpeed((v) => (document.activeElement?.id === "speed" ? v : String(state.config.speed)));
    }
  }, [state]);

  async function act(action: "load" | "start" | "pause" | "resume" | "reset" | "step") {
    try {
      setState(await api.simAction(action));
      setError(null);
      await poll();
    } catch (e) {
      setError(describeError(e));
    }
  }

  async function send(id: string, value: boolean | number) {
    try {
      await api.simInputs({ [id]: value });
      setSent((p) => ({ ...p, [id]: value }));
      setError(null);
    } catch (e) {
      setError(describeError(e));
    }
  }

  async function applyConfig() {
    try {
      setState(await api.simConfig(Number(tick), Number(speed)));
      setError(null);
    } catch (e) {
      setError(describeError(e));
    }
  }

  const status = state?.status ?? "unloaded";
  const canStart = status === "idle";
  const canResume = status === "paused";
  const loaded = status !== "unloaded";
  const q = filter.toLowerCase();
  const fromPlc = state?.stats.plc_commands ?? {};
  const writes = state?.stats.plc_writes ?? {};

  return (
    <div className="page">
      <section className="main">
        <div className="detail-title">
          Simulación
          <span className="title-actions">
            <HelpButton title="Cómo usar la simulación" topics={SIMULATION_GUIDE} initial="control" />
            <span className={`chip ${status}`}>{STATUS[status]}</span>{" "}
            <span className="mono">t = {fmt(state?.time_s)} s</span>
          </span>
        </div>
        <div className="sim-bar">
          <button className="btn" onClick={() => void act("load")} disabled={state?.looping}>Cargar planta</button>
          <button className="btn primary" onClick={() => void act("start")} disabled={!canStart}>Iniciar</button>
          <button className="btn" onClick={() => void act("pause")} disabled={status !== "running"}>Pausar</button>
          <button className="btn" onClick={() => void act("resume")} disabled={!canResume}>Reanudar</button>
          <button className="btn" onClick={() => void act("step")} disabled={!loaded || state?.looping}>Paso</button>
          <button className="btn danger" onClick={() => void act("reset")} disabled={!loaded}>Reiniciar</button>
          <span className="sep" />
          <span>Periodo (s)</span>
          <input id="tick" className="num-in" value={tick} onChange={(e) => setTick(e.target.value)} />
          <span>Velocidad ×</span>
          <input id="speed" className="num-in" value={speed} onChange={(e) => setSpeed(e.target.value)} />
          <button className="btn" onClick={() => void applyConfig()}>Aplicar</button>
          <span className="sep" />
          <span className="info">
            pasos {state?.stats.steps ?? 0} · atrasos {state?.stats.overruns ?? 0} · factor tiempo real{" "}
            {state?.stats.realtime_factor ? `${state.stats.realtime_factor.toFixed(0)}×` : "—"}
          </span>
        </div>
        {error && <Message kind="err">{error}</Message>}
        {(state?.stats.plc_comm_lost?.length ?? 0) > 0 && (
          <Message kind="err">
            Sin comunicación con el PLC ({state?.stats.plc_comm_lost?.join(", ")}). Revisa la pantalla
            Conexión PLC.
          </Message>
        )}
        {state?.stats.last_error && <Message kind="warnmsg">Último error del motor: {state.stats.last_error}</Message>}

        <div className="cols">
          <div className="card">
            <h4>Órdenes (PLC → gemelo) · entrada manual</h4>
            {!plc?.connected && (
              <p className="hint" style={{ margin: "6px 10px" }}>
                Sin conexión con el PLC: las órdenes solo se dan a mano aquí. Conecta en Conexión PLC.
              </p>
            )}
            {plc?.connected && status !== "running" && (
              <Message kind="warnmsg">
                Conectado al PLC, pero el gemelo solo lee sus órdenes al calcular un paso: pulsa «Iniciar» (o «Paso»).
              </Message>
            )}
            {plc?.connected && plc.mapping_changed && (
              <Message kind="warnmsg">
                Cambiaste el mapping con la conexión abierta: el enlace sigue con el anterior hasta que desconectes y
                vuelvas a conectar en Conexión PLC.
              </Message>
            )}
            <div className="grid-wrap">
              <table className="grid">
                <thead><tr><th className="num" /><th>Señal</th><th>Tipo</th><th>Del PLC</th><th>Manual</th></tr></thead>
                <tbody>
                  {commands.map((s, i) => (
                    <tr key={s.id}>
                      <td className="num">{i + 1}</td>
                      <td className="mono">{s.id}</td>
                      <td className="c">{s.data_type === "bool" ? "BOOL" : "REAL"}{s.unit ? ` (${s.unit})` : ""}</td>
                      <td className="c mono" title={s.id in fromPlc ? "Valor leído del PLC: manda sobre la entrada manual" : "No se lee del PLC (sin mapping activo o sin conexión)"}>
                        {s.id in fromPlc ? <span className="chip cmd">{fmt(fromPlc[s.id])}</span> : "—"}
                      </td>
                      <td className="c">
                        {s.data_type === "bool" ? (
                          <button
                            className={`toggle${sent[s.id] === true ? " on" : ""}`}
                            disabled={!loaded}
                            onClick={() => void send(s.id, sent[s.id] !== true)}
                          >
                            {sent[s.id] === true ? "1 · activa" : "0"}
                          </button>
                        ) : (
                          <>
                            <UnitInput
                              className="num-in"
                              value={drafts[s.id] ?? ""}
                              quantity={quantityOfSI(s.unit)}
                              placeholder={sent[s.id] === undefined ? "0" : String(sent[s.id])}
                              onChange={(v) => setDrafts((p) => ({ ...p, [s.id]: v }))}
                            />{" "}
                            <button
                              className="btn"
                              disabled={!loaded || !Number.isFinite(Number(drafts[s.id])) || (drafts[s.id] ?? "") === ""}
                              onClick={() => void send(s.id, Number(drafts[s.id]))}
                            >
                              Enviar
                            </button>
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {commands.length === 0 && <Empty>La planta no tiene órdenes.</Empty>}
            </div>
            <h4>Eventos</h4>
            <div className="grid-wrap" style={{ maxHeight: 160 }}>
              <table className="grid">
                <tbody>
                  {events.slice().reverse().map((e, i) => (
                    <tr key={i}><td className="mono">{e.code}</td><td>{e.message}</td></tr>
                  ))}
                </tbody>
              </table>
              {events.length === 0 && <Empty>Sin eventos.</Empty>}
            </div>
          </div>

          <div className="card">
            <h4>
              Señales hacia el PLC (gemelo → PLC){" "}
              <input className="num-in" style={{ width: 120, marginLeft: 8 }} placeholder="filtrar…" value={filter} onChange={(e) => setFilter(e.target.value)} />
            </h4>
            {Object.values(writes).some((w) => w.status === "writes_disabled") && (
              <Message kind="warnmsg">Escritura al PLC vetada: habilítala en Conexión PLC para que el PLC vea estas señales.</Message>
            )}
            {Object.entries(writes)
              .filter(([, w]) => w.status === "write_failed")
              .map(([id, w]) => (
                <Message key={id} kind="err">{id}: el PLC rechazó la escritura ({w.message})</Message>
              ))}
            <div className="grid-wrap" style={{ maxHeight: "none" }}>
              <table className="grid">
                <thead><tr><th className="num" /><th>Señal</th><th>Valor</th><th>Calidad</th><th>Al PLC</th></tr></thead>
                <tbody>
                  {data && Object.entries(data.signals)
                    .filter(([id]) => id.toLowerCase().includes(q))
                    .map(([id, v], i) => {
                      const a = data.analog[id];
                      const bad = a?.quality === "bad";
                      return (
                        <tr key={id}>
                          <td className="num">{i + 1}</td>
                          <td className="mono">{id}</td>
                          <td className="c">
                            {fmt(v)}
                            {a?.electrical != null && <span className="hint"> · {a.electrical.toFixed(2)} {a.electrical_unit}</span>}
                          </td>
                          <td className={`c ${bad ? "bad" : ""}`}>
                            {a ? (bad ? (a.diagnostic ?? "mala") : a.diagnostic?.endsWith("_undetected") ? `buena (${a.diagnostic})` : "buena") : ""}
                          </td>
                          <td className="c">
                            {writes[id] ? (
                              <span
                                className={`chip ${WRITE[writes[id].status]?.[1] ?? ""}`}
                                title={[WRITE[writes[id].status]?.[2], writes[id].message].filter(Boolean).join(": ")}
                              >
                                {WRITE[writes[id].status]?.[0] ?? writes[id].status}
                              </span>
                            ) : (
                              <span className="hint" title="Sin mapping activo hacia el PLC o sin conexión">—</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
              {!data && <Empty>Carga la planta y pulsa «Paso» o «Iniciar» para ver señales.</Empty>}
            </div>
          </div>
          <ForcingsPanel loaded={loaded} data={data} />
        </div>
      </section>
    </div>
  );
}
