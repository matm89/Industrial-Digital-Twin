import { useCallback, useEffect, useMemo, useState } from "react";
import { api, describeError } from "../api";
import { Empty, Filter, Message } from "../components";
import { compatiblePlcTypes } from "../nodeid";
import type { MappingView, OpcUaBrowseItem, OpcUaNodeCheck, Signal, SignalMapping } from "../types";

/**
 * Explorador OPC UA: navega el servidor de la configuración (solo lectura), comprueba los NodeId
 * del mapping y enlaza a mano un nodo con una señal. No calcula nada del proceso: solo construye
 * el mapping, que el backend valida al guardar.
 */

const STATUS_TEXT: Record<OpcUaNodeCheck["status"], string> = {
  ok: "Correcto",
  invalid_format: "Formato inválido",
  not_found: "No existe",
  not_variable: "No es variable",
  type_mismatch: "Tipo distinto",
};

const ROOT = "";

function show(v: OpcUaBrowseItem["value"]): string {
  if (v === null) return "";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toPrecision(6);
  return String(v);
}

/** Mapping de ``signal`` apuntando a ``nodeId``; conserva lo configurado (escalado, tag…). */
function linkedMapping(
  signal: Signal,
  current: SignalMapping | undefined,
  nodeId: string,
  dataType: string | null,
): SignalMapping | string {
  const compatible = compatiblePlcTypes(dataType);
  if (!compatible.length) return `El nodo es ${dataType ?? "de tipo desconocido"}: no encaja con ningún tipo del mapping`;
  const isBool = signal.data_type === "bool";
  if (isBool !== compatible.includes("BOOL")) {
    return `${signal.id} es ${isBool ? "BOOL" : "analógica"} y el nodo es ${dataType}: elige otra señal u otro nodo`;
  }
  const plcType = current && compatible.includes(current.plc_type) ? current.plc_type : compatible[0];
  const keep: SignalMapping = { ...(current ?? ({} as SignalMapping)) };
  for (const k of ["area", "db_number", "byte_offset", "bit_offset", "symbol"] as const) delete keep[k];
  return {
    ...keep,
    signal_id: signal.id,
    transport: "opcua",
    direction: signal.direction === "command" ? "plc_to_twin" : "twin_to_plc",
    plc_type: plcType,
    enabled: current?.enabled ?? true,
    access: current?.access ?? "read_only",
    node_id: nodeId,
  };
}

export function OpcUaExplorerPage() {
  const [children, setChildren] = useState<Map<string, OpcUaBrowseItem[]>>(new Map());
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<OpcUaBrowseItem | null>(null);
  const [useStable, setUseStable] = useState(false);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [view, setView] = useState<MappingView | null>(null);
  const [signalId, setSignalId] = useState("");
  const [linkMsg, setLinkMsg] = useState<{ kind: "okmsg" | "err"; text: string } | null>(null);
  const [checks, setChecks] = useState<OpcUaNodeCheck[] | null>(null);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [server, setServer] = useState<string>("");

  const load = useCallback(async (parent: string) => {
    setLoading((s) => new Set(s).add(parent));
    try {
      const items = await api.opcuaBrowse(parent || undefined);
      setChildren((m) => new Map(m).set(parent, items));
      setError(null);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setLoading((s) => {
        const next = new Set(s);
        next.delete(parent);
        return next;
      });
    }
  }, []);

  const reloadMapping = useCallback(async () => {
    const [m, s] = await Promise.all([api.mapping(), api.signals()]);
    setView(m);
    setSignals(s);
  }, []);

  const runCheck = useCallback(async () => {
    setChecking(true);
    try {
      setChecks(await api.opcuaCheck());
      setCheckError(null);
    } catch (e) {
      setCheckError(describeError(e));
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void load(ROOT);
    reloadMapping().catch((e) => setError(describeError(e)));
    // misma configuración (URL, usuario y seguridad) que Conexión PLC
    api
      .plcConfig()
      .then((c) => {
        const o = c.opcua;
        if (!o) return setServer("");
        const sec = o.security_policy === "None" ? "sin cifrar" : `${o.security_policy} / ${o.security_mode}`;
        setServer(`${o.url} · ${sec}${o.username ? ` · ${o.username}` : ""}`);
      })
      .catch(() => setServer(""));
  }, [load, reloadMapping]);

  const byId = useMemo(() => new Map((view?.mapping.mappings ?? []).map((m) => [m.signal_id, m])), [view]);

  function toggle(item: OpcUaBrowseItem) {
    const next = new Set(open);
    if (next.has(item.node_id)) next.delete(item.node_id);
    else {
      next.add(item.node_id);
      if (!children.has(item.node_id)) void load(item.node_id);
    }
    setOpen(next);
  }

  // filas visibles del árbol (aplanado con su profundidad)
  const rows: { item: OpcUaBrowseItem; depth: number }[] = [];
  const walk = (parent: string, depth: number) => {
    for (const item of children.get(parent) ?? []) {
      rows.push({ item, depth });
      if (open.has(item.node_id)) walk(item.node_id, depth + 1);
    }
  };
  walk(ROOT, 0);

  const isVariable = selected?.node_class === "Variable";
  const compatible = compatiblePlcTypes(selected?.data_type);
  const nodeId = selected ? (useStable ? selected.stable_id : selected.node_id) : "";
  // señales cuyo tipo encaja con el nodo elegido (BOOL ↔ Boolean; analógicas ↔ numéricos)
  const candidates = signals.filter((s) =>
    compatible.length ? (s.data_type === "bool") === compatible.includes("BOOL") : false,
  );
  const linkedTo = selected
    ? (view?.mapping.mappings ?? []).filter(
        (m) => m.transport === "opcua" && (m.node_id === selected.node_id || m.node_id === selected.stable_id),
      )
    : [];

  async function link() {
    const signal = signals.find((s) => s.id === signalId);
    if (!selected || !signal) return;
    const built = linkedMapping(signal, byId.get(signal.id), nodeId, selected.data_type);
    if (typeof built === "string") return setLinkMsg({ kind: "err", text: built });
    try {
      await api.saveMapping(built);
      await reloadMapping();
      setLinkMsg({ kind: "okmsg", text: `${signal.id} → ${nodeId} (${built.plc_type}). Guardado en el mapping.` });
      if (checks) void runCheck();
    } catch (e) {
      setLinkMsg({
        kind: "err",
        text: `${describeError(e)}. Si falta el escalado u otro dato, termínalo en Mapping PLC.`,
      });
    }
  }

  const bad = (checks ?? []).filter((c) => c.status !== "ok").length;

  return (
    <div className="page">
      <section className="main">
        <div className="detail-title">Explorador OPC UA</div>
        <p className="hint" style={{ margin: "4px 12px" }}>
          Navega el servidor configurado en Conexión PLC (solo lectura, no hace falta estar conectado), elige una
          variable y enlázala con una señal. «Comprobar mapping» revisa que cada NodeId exista y que su tipo encaje.
        </p>
        {error && <Message kind="err">{error}</Message>}
        <div className="cols">
          <div className="card">
            <h4>
              Servidor{server && <span className="hint"> {server}</span>}{" "}
              <button className="btn" style={{ float: "right" }} onClick={() => { setChildren(new Map()); setOpen(new Set()); void load(ROOT); }}>
                Recargar
              </button>
            </h4>
            <div className="grid-wrap">
              <table className="grid">
                <thead>
                  <tr><th>Nodo</th><th>Clase</th><th>Tipo</th><th>Valor</th></tr>
                </thead>
                <tbody>
                  {rows.map(({ item, depth }) => (
                    <tr
                      key={`${depth}:${item.node_id}`}
                      className={`tree-row click${selected?.node_id === item.node_id ? " sel" : ""}`}
                      onClick={() => { setSelected(item); setLinkMsg(null); }}
                      title={item.node_id}
                    >
                      <td style={{ paddingLeft: 4 + depth * 16 }}>
                        <span className="tree-tog" onClick={(e) => { e.stopPropagation(); if (item.has_children) toggle(item); }}>
                          {item.has_children ? (loading.has(item.node_id) ? "…" : open.has(item.node_id) ? "▾" : "▸") : ""}
                        </span>
                        {item.display_name}
                      </td>
                      <td className="c">{item.node_class}</td>
                      <td className="c">{item.data_type ?? ""}</td>
                      <td className="mono">{show(item.value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {loading.has(ROOT) && <Empty>Leyendo el servidor…</Empty>}
              {!loading.has(ROOT) && rows.length === 0 && !error && <Empty>El servidor no devuelve nodos.</Empty>}
            </div>
          </div>
          <div className="card">
            <h4>Enlazar con una señal</h4>
            <div className="link-panel">
              {!selected && <p className="hint">Elige una variable del árbol.</p>}
              {selected && (
                <>
                  <Filter label="Nodo"><input readOnly value={selected.display_name} /></Filter>
                  <Filter label="NodeId"><input readOnly className="mono" value={nodeId} /></Filter>
                  <label className="hint">
                    <input type="checkbox" checked={useStable} onChange={(e) => setUseStable(e.target.checked)} /> Usar la URI
                    del espacio de nombres (nsu=…): no cambia si el servidor renumera sus espacios
                  </label>
                  <Filter label="Tipo">
                    <input readOnly value={selected.data_type ? `${selected.data_type} → ${compatible.join(" / ") || "sin tipo de PLC equivalente"}` : selected.node_class} />
                  </Filter>
                  {linkedTo.length > 0 && (
                    <p className="hint">Ya enlazado con: {linkedTo.map((m) => m.signal_id).join(", ")}</p>
                  )}
                  {!isVariable && <p className="hint">Solo las variables se pueden enlazar.</p>}
                  {isVariable && !compatible.length && (
                    <p className="hint err-text">Este tipo no corresponde a ningún tipo de PLC del mapping.</p>
                  )}
                  {isVariable && compatible.length > 0 && (
                    <>
                      <Filter label="Señal">
                        <select value={signalId} onChange={(e) => { setSignalId(e.target.value); setLinkMsg(null); }}>
                          <option value="">— elige una señal —</option>
                          {candidates.map((s) => {
                            const m = byId.get(s.id);
                            const where = m ? ` · ahora: ${m.transport === "opcua" ? m.node_id : m.transport}` : " · sin mapping";
                            return (
                              <option key={s.id} value={s.id}>
                                {s.id} ({s.direction === "command" ? "PLC → gemelo" : "gemelo → PLC"}){where}
                              </option>
                            );
                          })}
                        </select>
                      </Filter>
                      <div className="tab-actions" style={{ justifyContent: "flex-start" }}>
                        <button className="btn primary" disabled={!signalId} onClick={() => void link()}>
                          Enlazar
                        </button>
                      </div>
                    </>
                  )}
                  {linkMsg && <Message kind={linkMsg.kind}>{linkMsg.text}</Message>}
                </>
              )}
            </div>
          </div>
          <div className="card" style={{ gridColumn: "1 / -1" }}>
            <h4>
              NodeId del mapping{checks ? ` · ${checks.length} señales, ${bad} con problemas` : ""}{" "}
              <button className="btn" style={{ float: "right" }} disabled={checking} onClick={() => void runCheck()}>
                {checking ? "Comprobando…" : "Comprobar mapping"}
              </button>
            </h4>
            {checkError && <Message kind="err">{checkError}</Message>}
            <div className="grid-wrap">
              <table className="grid">
                <thead>
                  <tr><th>Señal</th><th>NodeId</th><th>Tipo PLC</th><th>Tipo en servidor</th><th>Valor</th><th>Estado</th><th>Detalle</th></tr>
                </thead>
                <tbody>
                  {(checks ?? []).map((c) => (
                    <tr key={c.signal_id}>
                      <td className="mono">{c.signal_id}{c.enabled ? "" : " (deshabilitada)"}</td>
                      <td className="mono">{c.node_id}</td>
                      <td className="c">{c.plc_type}</td>
                      <td className="c">{c.data_type ?? ""}</td>
                      <td className="mono">{show(c.value)}</td>
                      <td className="c"><span className={`chip ${c.status === "ok" ? "ok" : "bad"}`}>{STATUS_TEXT[c.status]}</span></td>
                      <td>{c.status === "ok" ? "" : c.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {checks === null && <Empty>Pulsa «Comprobar mapping» para revisar los NodeId contra el servidor.</Empty>}
              {checks?.length === 0 && <Empty>No hay señales con transporte OPC UA en el mapping.</Empty>}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
