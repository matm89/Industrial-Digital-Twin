import { useState } from "react";
import { api, describeError } from "./api";
import { Filter, Message, Modal } from "./components";
import type { AnalogProfile } from "./types";

const TYPES = ["INT", "UINT", "WORD", "DINT", "UDINT", "DWORD", "BYTE", "REAL"];

function numberOrNull(text: string): number | null {
  return text.trim() === "" || !Number.isFinite(Number(text)) ? null : Number(text);
}

/** Alta y edición de un perfil de entrada analógica (crudo de la escala y valores de fallo). */
export function ProfileEditor(props: {
  current?: AnalogProfile;
  used: number;
  onClose: () => void;
  onSaved: () => void | Promise<void>;
}) {
  const { current, used } = props;
  const [id, setId] = useState(current?.id ?? "");
  const [name, setName] = useState(current?.name ?? "");
  const [plcType, setPlcType] = useState(current?.plc_type ?? "INT");
  const [rawMin, setRawMin] = useState(String(current?.raw_min ?? "0"));
  const [rawMax, setRawMax] = useState(String(current?.raw_max ?? ""));
  const [open, setOpen] = useState(current?.open_circuit_raw == null ? "" : String(current.open_circuit_raw));
  const [short, setShort] = useState(current?.short_circuit_raw == null ? "" : String(current.short_circuit_raw));
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  async function save() {
    const lo = numberOrNull(rawMin);
    const hi = numberOrNull(rawMax);
    if (!id.trim() || !name.trim()) return setError("Indica id y nombre");
    if (lo === null || hi === null) return setError("Indica el crudo mínimo y máximo");
    for (const [label, v] of [["hilo roto", open], ["cortocircuito", short]] as const) {
      if (v.trim() !== "" && numberOrNull(v) === null) return setError(`El valor de ${label} no es un número`);
    }
    try {
      await api.saveProfile({
        id: id.trim(),
        name: name.trim(),
        plc_type: plcType,
        raw_min: lo,
        raw_max: hi,
        open_circuit_raw: numberOrNull(open),
        short_circuit_raw: numberOrNull(short),
      });
      await props.onSaved();
    } catch (e) {
      setError(describeError(e));
    }
  }

  async function remove() {
    if (!current) return;
    try {
      await api.deleteProfile(current.id);
      await props.onSaved();
    } catch (e) {
      setError(describeError(e));
    }
  }

  const input = (value: string, set: (v: string) => void, placeholder?: string, disabled = false) => (
    <input value={value} onChange={(e) => set(e.target.value)} placeholder={placeholder} disabled={disabled} />
  );

  return (
    <Modal
      title={current ? `Perfil ${current.name}` : "Nuevo perfil de entrada analógica"}
      onClose={props.onClose}
      footer={
        <>
          {current && (
            <button
              className="btn danger"
              style={{ marginRight: "auto" }}
              disabled={used > 0}
              title={used > 0 ? "Hay señales que usan este perfil" : undefined}
              onClick={() => (confirmDelete ? void remove() : setConfirmDelete(true))}
            >
              {confirmDelete ? "Confirmar eliminación" : "Eliminar"}
            </button>
          )}
          <button className="btn" onClick={props.onClose}>Cancelar</button>
          <button className="btn primary" onClick={() => void save()}>Guardar</button>
        </>
      }
    >
      {error && <Message kind="err">{error}</Message>}
      <p className="hint" style={{ marginTop: 0 }}>
        El crudo mínimo y máximo corresponden a la escala de cada sensor que use el perfil. Los valores de
        fallo se escriben con señal 4-20 mA cuando el hilo se rompe o hay un cortocircuito; vacío = no escribir.
        {used > 0 && ` Lo usan ${used} señales: los cambios les afectan a todas.`}
      </p>
      <Filter label="Id">{input(id, setId, "p. ej. s7-1500-ai", Boolean(current))}</Filter>
      <Filter label="Nombre">{input(name, setName, "p. ej. S7-1500 por OPC UA")}</Filter>
      <Filter label="Tipo PLC">
        <select value={plcType} onChange={(e) => setPlcType(e.target.value)}>
          {TYPES.map((t) => <option key={t}>{t}</option>)}
        </select>
      </Filter>
      <Filter label="Crudo mín.">{input(rawMin, setRawMin)}</Filter>
      <Filter label="Crudo máx.">{input(rawMax, setRawMax, "p. ej. 27648")}</Filter>
      <Filter label="Hilo roto">{input(open, setOpen, "p. ej. 32767")}</Filter>
      <Filter label="Cortocircuito">{input(short, setShort, "p. ej. 32767")}</Filter>
    </Modal>
  );
}
