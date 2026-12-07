import { useState } from "react";
import { api, describeError } from "./api";
import { Filter, Message, Modal } from "./components";
import { NODEID_EXAMPLE, nodeIdProblem } from "./nodeid";
import type { AnalogInputRaw, Scaling, Signal, SignalMapping, Transport } from "./types";

const REAL_TYPES = ["REAL", "INT", "UINT", "WORD", "DINT", "UDINT", "DWORD", "BYTE"];

function numberOrNull(text: string): number | null {
  return text.trim() === "" || !Number.isFinite(Number(text)) ? null : Number(text);
}

// Valores típicos de una entrada analógica S7-1500; solo se aplican si el usuario los pide.
const S7_1500_AI = { raw_min: "0", raw_max: "27648", open: "32767", short: "32767" };

export function MappingEditor(props: {
  signal: Signal;
  current?: SignalMapping;
  /** Equipos: se editan el crudo y los fallos de la entrada; Mapping PLC: solo se muestran. */
  editAnalogInput?: boolean;
  onClose: () => void;
  onSaved: () => void | Promise<void>;
}) {
  const { signal, current } = props;
  const isBool = signal.data_type === "bool";
  const command = signal.direction === "command";
  // Las entradas analógicas escalan su escala (SI) ↔ el crudo de analog_input.
  const analogInput = signal.range_min != null && signal.range_max != null;
  const editAi = analogInput && Boolean(props.editAnalogInput);
  const savedAi = current?.analog_input ?? null;
  const [ai, setAi] = useState({
    raw_min: String(savedAi?.raw_min ?? ""),
    raw_max: String(savedAi?.raw_max ?? ""),
    open: savedAi?.open_circuit_raw == null ? "" : String(savedAi.open_circuit_raw),
    short: savedAi?.short_circuit_raw == null ? "" : String(savedAi.short_circuit_raw),
  });
  const [transport, setTransport] = useState<Transport>(current?.transport ?? "s7");
  const [plcType, setPlcType] = useState(current?.plc_type ?? (isBool ? "BOOL" : analogInput ? "INT" : "REAL"));
  const [enabled, setEnabled] = useState(current?.enabled ?? true);
  const [access, setAccess] = useState(current?.access ?? "read_only");
  const [area, setArea] = useState(current?.area ?? "M");
  const [db, setDb] = useState(String(current?.db_number ?? ""));
  const [byte, setByte] = useState(String(current?.byte_offset ?? ""));
  const [bit, setBit] = useState(String(current?.bit_offset ?? "0"));
  const [node, setNode] = useState(current?.node_id ?? "");
  const [symbol, setSymbol] = useState(current?.symbol ?? "");
  const [tag, setTag] = useState(current?.plc_tag ?? "");
  const [invert, setInvert] = useState(current?.invert ?? false);
  const [useScaling, setUseScaling] = useState(Boolean(current?.scaling));
  const [sc, setSc] = useState({
    si_min: String(current?.scaling?.si_min ?? ""),
    si_max: String(current?.scaling?.si_max ?? ""),
    raw_min: String(current?.scaling?.raw_min ?? ""),
    raw_max: String(current?.scaling?.raw_max ?? ""),
    clamp: current?.scaling?.clamp ?? true,
  });
  const [badRaw, setBadRaw] = useState(current?.bad_raw == null ? "" : String(current.bad_raw));
  const [error, setError] = useState<string | null>(null);

  const isReal = !isBool;
  // Una entrada analógica usa analog_input en lugar del escalado manual.
  const scalingRequired = isReal && !analogInput && plcType !== "REAL";
  const withScaling = isReal && !analogInput && (scalingRequired || useScaling);

  function buildAi(): AnalogInputRaw | null | string {
    if (!editAi) return savedAi;
    if ([ai.raw_min, ai.raw_max, ai.open, ai.short].every((v) => v.trim() === "")) return null;
    const lo = numberOrNull(ai.raw_min);
    const hi = numberOrNull(ai.raw_max);
    if (lo === null || hi === null) return "Indica el crudo mínimo y máximo de la entrada";
    for (const [label, v] of [["hilo roto", ai.open], ["cortocircuito", ai.short]] as const) {
      if (v.trim() !== "" && numberOrNull(v) === null) return `El valor de ${label} no es un número`;
    }
    return { raw_min: lo, raw_max: hi, open_circuit_raw: numberOrNull(ai.open), short_circuit_raw: numberOrNull(ai.short) };
  }

  function build(): SignalMapping | string {
    const base: SignalMapping = {
      signal_id: signal.id,
      transport,
      direction: command ? "plc_to_twin" : "twin_to_plc",
      plc_type: plcType,
      enabled,
      access: command ? "read_only" : access,
      plc_tag: tag.trim() || null,
    };
    if (transport === "opcua") {
      if (!node.trim()) return "Indica el NodeId";
      const problem = nodeIdProblem(node);
      if (problem) return problem;
      base.node_id = node.trim();
    } else if (transport === "plcsim") {
      if (!symbol.trim()) return "Indica la variable (DB.Miembro)";
      base.symbol = symbol.trim();
    } else {
      const b = numberOrNull(byte);
      if (b === null) return "Indica el byte (offset)";
      base.area = area;
      base.byte_offset = b;
      if (area === "DB") {
        const d = numberOrNull(db);
        if (d === null) return "Indica el número de DB";
        base.db_number = d;
      }
      if (isBool) base.bit_offset = numberOrNull(bit) ?? 0;
    }
    if (isBool) base.invert = invert;
    if (analogInput) {
      const built = buildAi();
      if (typeof built === "string") return built;
      if (built) base.analog_input = built;
    }
    if (withScaling) {
      const vals = [sc.si_min, sc.si_max, sc.raw_min, sc.raw_max].map(numberOrNull);
      if (vals.some((v) => v === null)) return "Completa el escalado (SI y crudo, mínimo y máximo)";
      const [si_min, si_max, raw_min, raw_max] = vals as number[];
      const scaling: Scaling = { si_min, si_max, raw_min, raw_max, clamp: sc.clamp };
      base.scaling = scaling;
    }
    if (isReal && badRaw.trim() !== "") {
      const v = numberOrNull(badRaw);
      if (v === null) return "El valor crudo de medida mala no es un número";
      base.bad_raw = v;
    }
    return base;
  }

  async function save() {
    const built = build();
    if (typeof built === "string") return setError(built);
    try {
      await api.saveMapping(built);
      await props.onSaved();
    } catch (e) {
      setError(describeError(e));
    }
  }

  async function remove() {
    try {
      await api.deleteMapping(signal.id);
      await props.onSaved();
    } catch (e) {
      setError(describeError(e));
    }
  }

  const num = (value: string, set: (v: string) => void, placeholder?: string) => (
    <input value={value} onChange={(e) => set(e.target.value)} placeholder={placeholder} />
  );

  return (
    <Modal
      title={`Mapping de ${signal.id}`}
      onClose={props.onClose}
      footer={
        <>
          {current && <button className="btn danger" onClick={() => void remove()}>Quitar</button>}
          <button className="btn" onClick={props.onClose}>Cancelar</button>
          <button className="btn primary" onClick={() => void save()}>Guardar</button>
        </>
      }
    >
      {error && <Message kind="err">{error}</Message>}
      <p className="hint" style={{ marginTop: 0 }}>
        {signal.description} · {command ? "El PLC escribe, el gemelo lee" : "El gemelo escribe, el PLC lee"}
      </p>
      <Filter label="Transporte">
        <select value={transport} onChange={(e) => setTransport(e.target.value as Transport)}>
          <option value="s7">S7comm (marcas / DB)</option>
          <option value="opcua">OPC UA</option>
          <option value="plcsim">PLCSIM Advanced (variable)</option>
        </select>
      </Filter>
      <Filter label="Tipo PLC">
        <select value={plcType} onChange={(e) => setPlcType(e.target.value)} disabled={isBool}>
          {(isBool ? ["BOOL"] : REAL_TYPES).map((t) => <option key={t}>{t}</option>)}
        </select>
      </Filter>
      {transport === "s7" ? (
        <>
          <Filter label="Área">
            <select value={area} onChange={(e) => setArea(e.target.value)}>
              <option value="M">Marcas (M)</option>
              <option value="DB">Bloque de datos (DB)</option>
            </select>
          </Filter>
          {area === "DB" && <Filter label="Nº de DB">{num(db, setDb)}</Filter>}
          <Filter label="Byte">{num(byte, setByte, "offset")}</Filter>
          {isBool && <Filter label="Bit (0–7)">{num(bit, setBit)}</Filter>}
        </>
      ) : transport === "opcua" ? (
        <>
          <Filter label="NodeId">{num(node, setNode, NODEID_EXAMPLE)}</Filter>
          {node.trim() && nodeIdProblem(node) ? (
            <p className="hint err-text">{nodeIdProblem(node)}</p>
          ) : (
            <p className="hint">
              NodeId completo: <span className="mono">ns=&lt;índice&gt;;s=&lt;nombre&gt;</span>, p. ej.{" "}
              <span className="mono">{NODEID_EXAMPLE}</span>. Puedes copiarlo de UaExpert o elegirlo en
              Mapping PLC → Explorador OPC UA.
            </p>
          )}
        </>
      ) : (
        <Filter label="Variable">{num(symbol, setSymbol, "DB_TwinToPLC.Tank01.Level")}</Filter>
      )}
      <Filter label="Tag PLC">{num(tag, setTag, "opcional")}</Filter>
      {isBool && (
        <label className="hint">
          <input type="checkbox" checked={invert} onChange={(e) => setInvert(e.target.checked)} /> Polaridad invertida (NC)
        </label>
      )}
      {analogInput && (
        <>
          <p className="hint">
            Entrada {signal.electrical_signal === "0-10V" ? "0-10 V" : "4-20 mA"} · escala {signal.range_min} …{" "}
            {signal.range_max} {signal.unit} ↔ crudo del PLC.{" "}
            {signal.electrical_signal === "0-10V"
              ? "Con 0-10 V la rotura no se detecta (el PLC lee el inicio de escala): no se usan los valores de fallo."
              : "Con 4-20 mA, al romperse el hilo o haber cortocircuito se escribe su valor de fallo."}
          </p>
          {editAi ? (
            <>
              <div className="tab-actions" style={{ justifyContent: "flex-start" }}>
                <button className="btn" onClick={() => { setAi(S7_1500_AI); setPlcType("INT"); }}>
                  Valores típicos S7-1500
                </button>
              </div>
              <Filter label="Crudo mín.">{num(ai.raw_min, (v) => setAi({ ...ai, raw_min: v }), "p. ej. 0")}</Filter>
              <Filter label="Crudo máx.">{num(ai.raw_max, (v) => setAi({ ...ai, raw_max: v }), "p. ej. 27648")}</Filter>
              <Filter label="Hilo roto">{num(ai.open, (v) => setAi({ ...ai, open: v }), "vacío = no escribir")}</Filter>
              <Filter label="Cortocircuito">{num(ai.short, (v) => setAi({ ...ai, short: v }), "vacío = no escribir")}</Filter>
            </>
          ) : (
            <p className="hint">
              {savedAi
                ? `Crudo ${savedAi.raw_min} … ${savedAi.raw_max} · hilo roto → ${savedAi.open_circuit_raw ?? "no escribe"} · cortocircuito → ${savedAi.short_circuit_raw ?? "no escribe"}.`
                : "Sin crudo ni valores de fallo."}{" "}
              Se configuran en Equipos → {signal.id} → pestaña PLC.
            </p>
          )}
        </>
      )}
      {isReal && !analogInput && !scalingRequired && (
        <label className="hint">
          <input type="checkbox" checked={useScaling} onChange={(e) => setUseScaling(e.target.checked)} /> Aplicar escalado
        </label>
      )}
      {withScaling && (
        <>
          <Filter label="SI mín.">{num(sc.si_min, (v) => setSc({ ...sc, si_min: v }), signal.unit ?? "")}</Filter>
          <Filter label="SI máx.">{num(sc.si_max, (v) => setSc({ ...sc, si_max: v }), signal.unit ?? "")}</Filter>
          <Filter label="Crudo mín.">{num(sc.raw_min, (v) => setSc({ ...sc, raw_min: v }))}</Filter>
          <Filter label="Crudo máx.">{num(sc.raw_max, (v) => setSc({ ...sc, raw_max: v }))}</Filter>
          <label className="hint">
            <input type="checkbox" checked={sc.clamp} onChange={(e) => setSc({ ...sc, clamp: e.target.checked })} /> Saturar al rango
          </label>
          <p className="hint">
            Unidad SI interna de la señal: <b>{signal.unit ?? "—"}</b>.
          </p>
        </>
      )}
      {isReal && !command && (
        <Filter label="Crudo si mala">
          {num(badRaw, setBadRaw, analogInput ? "vacío = valores de fallo de la entrada" : "vacío = no escribir")}
        </Filter>
      )}
      {!command && (
        <Filter label="Escritura">
          <select value={access} onChange={(e) => setAccess(e.target.value)}>
            <option value="read_only">Solo lectura (no escribe al PLC)</option>
            <option value="write_allowed">Autorizada (escribe al PLC)</option>
          </select>
        </Filter>
      )}
      <label className="hint">
        <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Mapping activo
      </label>
    </Modal>
  );
}
