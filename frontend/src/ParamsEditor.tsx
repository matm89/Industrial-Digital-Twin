import { useMemo, useState } from "react";
import { api, describeError } from "./api";
import { Message } from "./components";
import { SchemaForm } from "./SchemaForm";
import { fieldsOf, fromDraft, schemaByKind, toDraft, type Draft, type Schemas } from "./schema";
import type { Component } from "./types";

export function ParamsEditor(props: {
  component: Component;
  schemas: Schemas;
  onCancel: () => void;
  onSaved: () => void | Promise<void>;
}) {
  const { component: c, schemas } = props;
  const fields = useMemo(
    () => fieldsOf(schemaByKind(schemas, c.kind), schemas).filter((f) => !["kind", "id"].includes(f.key)),
    [schemas, c.kind],
  );
  const [draft, setDraft] = useState<Draft>(() => toDraft(c, fields));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save() {
    const { value, errors } = fromDraft(draft, fields);
    if (errors.length) {
      setError(errors.join("; "));
      return;
    }
    setBusy(true);
    try {
      await api.updateComponent({ ...value, kind: c.kind, id: c.id } as Component);
      await props.onSaved();
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="params-edit">
      {error && <Message kind="err">{error}</Message>}
      <div className="tab-actions">
        <button className="btn" onClick={props.onCancel}>Cancelar</button>
        <button className="btn primary" disabled={busy} onClick={() => void save()}>Guardar</button>
      </div>
      <SchemaForm
        fields={fields}
        draft={draft}
        onChange={(k, v) => setDraft((d) => ({ ...d, [k]: v }))}
      />
      <p className="hint">
        El servidor valida el cambio contra el resto de la planta; si rompe la integridad no se guarda.
      </p>
    </div>
  );
}
