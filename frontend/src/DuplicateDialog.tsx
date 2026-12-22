import { useState } from "react";
import { api, describeError } from "./api";
import { Filter, Message, Modal } from "./components";
import { optionLabel } from "./labels";
import type { Plant } from "./types";

const ID_MAX = 64;
const NAME_MAX = 80;

/** Siguiente id libre: sube el último número conservando los ceros (03-XV-109 → 03-XV-110). */
function nextId(id: string, taken: Set<string>): string {
  const [, head, digits, tail] = /^(.*?)(\d+)(\D*)$/.exec(id) ?? [null, `${id.slice(0, ID_MAX - 5)}-`, "1", ""];
  let n = BigInt(digits);
  let candidate: string;
  do {
    n += 1n;
    candidate = `${head}${String(n).padStart(digits.length, "0")}${tail}`;
  } while (taken.has(candidate));
  return candidate;
}

const lastNumber = (id: string) => /(\d+)\D*$/.exec(id)?.[1];

/** Id para la copia de un sensor: si compartía número con el equipo (TK-101 / LT-101), el nuevo. */
function sensorId(id: string, sourceId: string, newId: string, taken: Set<string>): string {
  const from = lastNumber(sourceId);
  const to = lastNumber(newId);
  if (from && to && lastNumber(id) === from) {
    const at = id.lastIndexOf(from);
    const candidate = id.slice(0, at) + to + id.slice(at + from.length);
    if (!taken.has(candidate)) return candidate;
  }
  return nextId(id, taken);
}

export function DuplicateDialog(props: {
  source: { id: string; name: string };
  plant: Plant;
  onClose: () => void;
  onDone: (id: string) => void | Promise<void>;
}) {
  const { source, plant } = props;
  const taken = new Set(
    [...plant.components, ...plant.connections, ...plant.sensors, ...plant.digital_sensors].map((x) => x.id),
  );
  const sensors = [...plant.sensors, ...plant.digital_sensors].filter((s) => s.target === source.id);
  const [id, setId] = useState(() => nextId(source.id, taken));
  // null = sin tocar: el nombre y los id de los sensores siguen al ID nuevo hasta que se editan.
  const [name, setName] = useState<string | null>(null);
  const [edited, setEdited] = useState<Record<string, string>>({});
  const [skipped, setSkipped] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const newId = id.trim();
  const suggestedName = source.name.includes(source.id)
    ? source.name.replace(source.id, newId)
    : `${source.name} (copia)`;
  const newName = name ?? suggestedName.slice(0, NAME_MAX);

  const used = new Set([...taken, newId, ...Object.values(edited)]);
  const rows = sensors.map((s) => {
    const value = edited[s.id] ?? sensorId(s.id, source.id, newId, used);
    used.add(value);
    return { sensor: s, id: value, on: !skipped.includes(s.id) };
  });
  const chosen = rows.filter((r) => r.on);

  async function submit() {
    setBusy(true);
    try {
      await api.duplicateEquipment({
        source_id: source.id,
        id: newId,
        ...(newName.trim() ? { name: newName.trim() } : {}),
        sensors: chosen.map((r) => ({ source_id: r.sensor.id, id: r.id.trim() })),
      });
    } catch (e) {
      setError(describeError(e));
      setBusy(false);
      return;
    }
    await props.onDone(newId);
  }

  return (
    <Modal
      title={`Duplicar ${source.name}`}
      onClose={() => { if (!busy) props.onClose(); }}
      footer={
        <>
          <button className="btn" disabled={busy} onClick={props.onClose}>Cancelar</button>
          <button
            className="btn primary"
            disabled={busy || !newId || chosen.some((r) => !r.id.trim())}
            onClick={() => void submit()}
          >
            {busy ? "Duplicando…" : "Duplicar"}
          </button>
        </>
      }
    >
      {error && <Message kind="err">{error}</Message>}
      <Filter label="ID nuevo">
        <input
          value={id}
          autoFocus
          onFocus={(e) => e.target.select()}
          onChange={(e) => setId(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && newId && !busy) void submit(); }}
        />
      </Filter>
      <Filter label="Nombre">
        <input value={newName} maxLength={NAME_MAX} onChange={(e) => setName(e.target.value)} />
      </Filter>
      {rows.length > 0 && (
        <>
          <p className="hint">Sensores que se copian con el equipo:</p>
          <div className="grid-wrap" style={{ maxHeight: 220 }}>
            <table className="grid">
              <thead><tr><th className="num" /><th>Original</th><th>Tipo</th><th>ID nuevo</th></tr></thead>
              <tbody>
                {rows.map(({ sensor, id: value, on }) => (
                  <tr key={sensor.id}>
                    <td className="num">
                      <input
                        type="checkbox"
                        aria-label={`Copiar ${sensor.id}`}
                        checked={on}
                        onChange={() =>
                          setSkipped(on ? [...skipped, sensor.id] : skipped.filter((x) => x !== sensor.id))
                        }
                      />
                    </td>
                    <td className="mono">{sensor.id}</td>
                    <td>{optionLabel("kind", sensor.kind)}</td>
                    <td>
                      <input
                        className="mono"
                        aria-label={`ID nuevo de ${sensor.id}`}
                        value={value}
                        disabled={!on}
                        onChange={(e) => setEdited({ ...edited, [sensor.id]: e.target.value })}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <p className="hint">
        Se copian los parámetros. No se copian las conexiones, el mapping al PLC, los fallos ni los forzados.
      </p>
    </Modal>
  );
}
