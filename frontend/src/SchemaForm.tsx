import { Filter } from "./components";
import { boolLabels, optionLabel } from "./labels";
import type { Draft, Field } from "./schema";

/** Formulario genérico: un campo por entrada de `fields`, en ese orden. */
export function SchemaForm(props: {
  fields: Field[];
  draft: Draft;
  onChange: (key: string, value: string | boolean) => void;
  /** Restringe las opciones de un campo de lista (p. ej. el tipo de sensor). */
  options?: Record<string, string[]>;
  locked?: string[];
}) {
  return (
    <div className="sform">
      {props.fields.map((f) => {
        const value = props.draft[f.key];
        const set = (v: string | boolean) => props.onChange(f.key, v);
        const locked = props.locked?.includes(f.key);
        const options = props.options?.[f.key] ?? f.options;
        if (f.kind === "boolean") {
          const [off, on] = boolLabels(f.key);
          return (
            <div key={f.key} title={f.description}>
              <Filter label={f.key}>
                <select
                  value={value === true ? "true" : "false"}
                  disabled={locked}
                  onChange={(e) => set(e.target.value === "true")}
                >
                  <option value="false">{off}</option>
                  <option value="true">{on}</option>
                </select>
              </Filter>
            </div>
          );
        }
        let input;
        if (options) {
          input = (
            <select value={String(value)} disabled={locked} onChange={(e) => set(e.target.value)}>
              {(f.nullable || !options.includes(String(value))) && <option value="">—</option>}
              {options.map((o) => (
                <option key={o} value={o}>{optionLabel(f.key, o)}</option>
              ))}
            </select>
          );
        } else if (f.kind === "json") {
          input = (
            <textarea
              className="mono"
              rows={5}
              value={String(value)}
              placeholder={f.nullable ? "vacío = sin valor" : "JSON"}
              onChange={(e) => set(e.target.value)}
            />
          );
        } else {
          input = (
            <input
              type="text"
              inputMode={f.kind === "string" ? "text" : "decimal"}
              value={String(value)}
              disabled={locked}
              placeholder={f.nullable ? "opcional" : undefined}
              onChange={(e) => set(e.target.value)}
            />
          );
        }
        return (
          <div key={f.key} title={f.description}>
            <Filter label={f.key}>{input}</Filter>
          </div>
        );
      })}
    </div>
  );
}
