import { useCallback, useEffect, useMemo, useState } from "react";
import { api, describeError } from "../api";
import { Empty, Filter, HeadField, Message, SearchIcon, StateIcon } from "../components";
import { MappingEditor } from "../MappingEditor";
import { ProfileEditor } from "../ProfileEditor";
import type { AnalogProfile, Issue, MappingView, Signal, SignalMapping } from "../types";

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

export function MappingPage() {
  const [view, setView] = useState<MappingView | null>(null);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [onlyUnmapped, setOnlyUnmapped] = useState(false);
  const [applied, setApplied] = useState({ text: "", unmapped: false });

  const [editing, setEditing] = useState<Signal | null>(null);
  const [editingProfile, setEditingProfile] = useState<AnalogProfile | "new" | null>(null);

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
  const profiles = view?.mapping.analog_profiles ?? [];
  const usage = (id: string) => (view?.mapping.mappings ?? []).filter((m) => m.analog_profile === id).length;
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
                      <td className="c" title={m?.analog_profile ? `perfil ${m.analog_profile}` : undefined}>
                        {m?.plc_type ?? ""}
                        {m?.analog_profile ? " · perfil" : ""}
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
        <div className="card" style={{ marginTop: 10 }}>
          <h4>
            Perfiles de entrada analógica{" "}
            <button className="btn" style={{ marginLeft: 8 }} onClick={() => setEditingProfile("new")}>Nuevo perfil</button>
          </h4>
          <p className="hint" style={{ margin: "0 10px 6px" }}>
            Cada PLC ve las entradas analógicas a su manera: crudo de la escala y valor con el hilo roto o en
            cortocircuito (4-20 mA). Las señales que usan un perfil cambian todas al editarlo.
          </p>
          <div className="grid-wrap">
            <table className="grid">
              <thead>
                <tr><th>Perfil</th><th>Tipo PLC</th><th>Crudo escala</th><th>Hilo roto</th><th>Cortocircuito</th><th>Señales</th></tr>
              </thead>
              <tbody>
                {profiles.map((p) => (
                  <tr key={p.id} className="click" onClick={() => setEditingProfile(p)}>
                    <td title={p.id}>{p.name}</td>
                    <td className="c">{p.plc_type}</td>
                    <td className="c mono">{p.raw_min} … {p.raw_max}</td>
                    <td className="c mono">{p.open_circuit_raw ?? "—"}</td>
                    <td className="c mono">{p.short_circuit_raw ?? "—"}</td>
                    <td className="c">{usage(p.id)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {profiles.length === 0 && <Empty>No hay perfiles.</Empty>}
          </div>
        </div>
      </section>
      {editingProfile && (
        <ProfileEditor
          key={editingProfile === "new" ? "new" : editingProfile.id}
          current={editingProfile === "new" ? undefined : editingProfile}
          used={editingProfile === "new" ? 0 : usage(editingProfile.id)}
          onClose={() => setEditingProfile(null)}
          onSaved={async () => {
            setEditingProfile(null);
            await reload();
          }}
        />
      )}
      {editing && (
        <MappingEditor
          key={editing.id}
          signal={editing}
          current={byId.get(editing.id)}
          profiles={profiles}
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
