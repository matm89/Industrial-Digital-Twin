import { useCallback, useEffect, useMemo, useState } from "react";
import { api, describeError } from "../api";
import { Empty, Filter, HeadField, Message, SearchIcon, StateIcon, Tabs } from "../components";
import { HelpButton } from "../help";
import { MappingEditor } from "../MappingEditor";
import { MAPPING_GUIDE } from "./Guides";
import { OpcUaExplorerPage } from "./OpcUaExplorer";
import { S7ExplorerPage } from "./S7Explorer";
import type { Issue, MappingView, Signal, SignalMapping } from "../types";

const WIDTH: Record<string, string> = {
  BOOL: "X", BYTE: "B", WORD: "W", INT: "W", UINT: "W", DWORD: "D", DINT: "D", UDINT: "D", REAL: "D",
};

const TRANSPORTS: Record<string, string> = { s7: "S7comm", opcua: "OPC UA", plcsim: "PLCSIM" };

/** Dirección en notación Siemens: M0.0, MB10, MW10, MD10 · DB1.DBX0.0, DB1.DBW10… */
function address(m: SignalMapping): string {
  if (m.transport === "opcua") return m.node_id ?? "—";
  if (m.transport === "plcsim") return m.symbol ?? "—";
  const w = WIDTH[m.plc_type] ?? "?";
  const bit = m.plc_type === "BOOL" ? `.${m.bit_offset}` : "";
  if (m.area === "DB") return `DB${m.db_number}.DB${w}${m.byte_offset}${bit}`;
  return m.plc_type === "BOOL" ? `M${m.byte_offset}${bit}` : `M${w}${m.byte_offset}`;
}

type View = "signals" | "opcua" | "s7";

const VIEWS: { id: View; label: string }[] = [
  { id: "signals", label: "Señales" },
  { id: "opcua", label: "Explorador OPC UA" },
  { id: "s7", label: "Explorador S7" },
];

function viewFromHash(): View {
  const sub = window.location.hash.replace(/^#\/?/, "").split("/")[1];
  return VIEWS.some((v) => v.id === sub) ? (sub as View) : "signals";
}

/** Mapping PLC: tabla de señales y, en subpestañas, los exploradores OPC UA y S7 que lo rellenan. */
export function MappingPage() {
  const [view, setView] = useState<View>(viewFromHash());

  useEffect(() => {
    const onHash = () => setView(viewFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  return (
    <div className="page-stack">
      <div className="page-tabs">
        <Tabs
          tabs={VIEWS}
          active={view}
          onChange={(v) => {
            window.location.hash = v === "signals" ? "#/mapping" : `#/mapping/${v}`;
          }}
        />
        {/* key: al cambiar de subpestaña, la guía abre por el apartado de esa subpestaña */}
        <HelpButton key={view} title="Cómo configurar el mapping PLC" topics={MAPPING_GUIDE} initial={view} />
      </div>
      {view === "signals" && <SignalsView />}
      {view === "opcua" && <OpcUaExplorerPage />}
      {view === "s7" && <S7ExplorerPage />}
    </div>
  );
}

function SignalsView() {
  const [view, setView] = useState<MappingView | null>(null);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [onlyUnmapped, setOnlyUnmapped] = useState(false);
  const [applied, setApplied] = useState({ text: "", unmapped: false });

  const [editing, setEditing] = useState<Signal | null>(null);

  const reload = useCallback(async () => {
    try {
      const [m, s, v] = await Promise.all([api.mapping(), api.signals(), api.mappingValidation()]);
      setView(m);
      setSignals(s);
      setIssues(v.issues);
      setError(null);
    } catch (e) {
      setError(describeError(e));
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const byId = useMemo(
    () => new Map((view?.mapping.mappings ?? []).map((m) => [m.signal_id, m])),
    [view],
  );
  const rows = signals.filter(
    (s) =>
      s.id.toLowerCase().includes(applied.text.toLowerCase()) &&
      (!applied.unmapped || !byId.get(s.id)?.enabled),
  );
  const errors = issues.filter((i) => i.severity === "error");
  const mapped = signals.filter((s) => byId.get(s.id)?.enabled).length;

  return (
    <div className="page">
      <section className="main">
        <div className="detail-title">Mapping de señales PLC</div>
        {error && <Message kind="err">{error}</Message>}
        <div className="head-grid">
          <HeadField label="Revisión">{view?.revision}</HeadField>
          <HeadField label="Huella"><span className="mono">{view?.digest}</span></HeadField>
          <HeadField label="Señales de la planta">{signals.length}</HeadField>
          <HeadField label="Mapeadas">{mapped}</HeadField>
          <HeadField label="Sin mapear">{signals.length - mapped}</HeadField>
          <HeadField label="Estado"><StateIcon state={errors.length ? "bad" : "ok"} /></HeadField>
        </div>
        {errors.map((i, n) => <Message key={n} kind="err">{i.message}</Message>)}
        <div className="tab-body" style={{ marginTop: 10 }}>
          <div className="toolbar">
            <Filter label="Señal">
              <input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && setApplied({ text, unmapped: onlyUnmapped })} />
            </Filter>
            <label className="info">
              <input type="checkbox" checked={onlyUnmapped} onChange={(e) => setOnlyUnmapped(e.target.checked)} /> Solo sin mapear
            </label>
            <button className="btn" onClick={() => setApplied({ text, unmapped: onlyUnmapped })}><SearchIcon /> Buscar</button>
            <span className="info">Haz clic en una señal para editar su mapping.</span>
          </div>
          <div className="grid-wrap">
            <table className="grid">
              <thead>
                <tr><th className="num" /><th>Señal</th><th>Sentido</th><th>Tipo</th><th>Transporte</th><th>Dirección PLC</th><th>Tipo PLC</th><th>Escritura</th><th>Estado</th></tr>
              </thead>
              <tbody>
                {rows.map((s, i) => {
                  const m = byId.get(s.id);
                  return (
                    <tr key={s.id} className="click" onClick={() => setEditing(s)}>
                      <td className="num">{i + 1}</td>
                      <td className="mono">{s.id}</td>
                      <td className="c"><span className={`chip ${s.direction === "command" ? "cmd" : "fb"}`}>{s.direction === "command" ? "PLC → gemelo" : "gemelo → PLC"}</span></td>
                      <td className="c">{s.data_type === "bool" ? "BOOL" : "REAL"}</td>
                      <td className="c">{m ? TRANSPORTS[m.transport] : ""}</td>
                      <td className="mono">{m ? address(m) : ""}</td>
                      <td className="c" title={m?.analog_input ? `crudo ${m.analog_input.raw_min} … ${m.analog_input.raw_max}` : undefined}>
                        {m?.plc_type ?? ""}
                      </td>
                      <td className="c">{m && m.direction === "twin_to_plc" ? (m.access === "write_allowed" ? "autorizada" : "solo lectura") : ""}</td>
                      <td className="c">{m ? (m.enabled ? <StateIcon state="ok" /> : "deshabilitado") : <StateIcon state="warn" />}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {rows.length === 0 && <Empty>No hay señales que mostrar.</Empty>}
          </div>
        </div>
      </section>
      {editing && (
        <MappingEditor
          key={editing.id}
          signal={editing}
          current={byId.get(editing.id)}
          // Los sensores de un equipo se configuran aquí; las entradas de planta, en Equipos.
          editAnalogInput={editing.owner_id !== editing.id}
          onClose={() => setEditing(null)}
          onSaved={async () => {
            setEditing(null);
            await reload();
          }}
        />
      )}
    </div>
  );
}
