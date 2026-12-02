// Esquemas del backend (OpenAPI) para generar formularios sin duplicar reglas en el FE.
import type { Json } from "./types";

interface RawSchema {
  type?: string;
  enum?: Json[];
  const?: Json;
  anyOf?: RawSchema[];
  $ref?: string;
  properties?: Record<string, RawSchema>;
  required?: string[];
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  description?: string;
  title?: string;
  default?: Json;
}

export type Schemas = Record<string, RawSchema>;
export type FieldKind = "string" | "number" | "integer" | "boolean" | "json";

export interface Field {
  key: string;
  kind: FieldKind;
  options?: string[];
  nullable: boolean;
  required: boolean;
  min?: number;
  max?: number;
  exclusiveMin?: number;
  description?: string;
  default?: Json;
}

let cache: Promise<Schemas> | null = null;

export function loadSchemas(): Promise<Schemas> {
  cache ??= fetch("./openapi.json")
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`openapi ${r.status}`))))
    .then((d: { components: { schemas: Schemas } }) => d.components.schemas)
    .catch((e) => {
      cache = null;
      throw e;
    });
  return cache;
}

function deref(raw: RawSchema, schemas: Schemas): RawSchema {
  if (raw.$ref) {
    const name = raw.$ref.split("/").pop() ?? "";
    return schemas[name] ?? raw;
  }
  return raw;
}

function toField(key: string, raw: RawSchema, required: boolean, schemas: Schemas): Field {
  let nullable = false;
  let cur = raw;
  if (cur.anyOf) {
    const rest = cur.anyOf.filter((o) => o.type !== "null");
    nullable = rest.length !== cur.anyOf.length;
    cur = rest.length === 1 ? { ...rest[0], description: raw.description } : { description: raw.description };
  }
  const resolved = deref(cur, schemas);
  const description = cur.description ?? resolved.description;
  const base = { key, nullable, required, description, default: raw.default ?? resolved.default };
  if (resolved.enum) return { ...base, kind: "string", options: resolved.enum.map(String) };
  switch (resolved.type) {
    case "string":
      return { ...base, kind: "string" };
    case "boolean":
      return { ...base, kind: "boolean" };
    case "integer":
    case "number":
      return {
        ...base,
        kind: resolved.type,
        min: resolved.minimum,
        max: resolved.maximum,
        exclusiveMin: resolved.exclusiveMinimum,
      };
    default:
      return { ...base, kind: "json" };
  }
}

export function schemaByKind(schemas: Schemas, kind: string): RawSchema | undefined {
  return Object.values(schemas).find((s) => s.properties?.kind?.const === kind);
}

export function fieldsOf(schema: RawSchema | undefined, schemas: Schemas): Field[] {
  if (!schema?.properties) return [];
  const required = new Set(schema.required ?? []);
  return Object.entries(schema.properties).map(([k, v]) => toField(k, v, required.has(k), schemas));
}

export type Draft = Record<string, string | boolean>;

export function toDraft(value: Record<string, Json | undefined>, fields: Field[]): Draft {
  const d: Draft = {};
  for (const f of fields) {
    const v = value[f.key] === undefined ? f.default : value[f.key];
    if (f.kind === "boolean") d[f.key] = v === true;
    else if (f.kind === "json") d[f.key] = v === null || v === undefined ? "" : JSON.stringify(v, null, 2);
    else d[f.key] = v === null || v === undefined ? "" : String(v);
  }
  return d;
}

/** Convierte el borrador en valores; los campos vacíos opcionales se omiten (o van a null). */
export function fromDraft(
  draft: Draft,
  fields: Field[],
): { value: Record<string, Json>; errors: string[] } {
  const value: Record<string, Json> = {};
  const errors: string[] = [];
  for (const f of fields) {
    const raw = draft[f.key];
    if (f.kind === "boolean") {
      value[f.key] = raw === true;
      continue;
    }
    const text = String(raw ?? "").trim();
    if (text === "") {
      if (f.nullable) value[f.key] = null;
      else if (f.required) errors.push(`${f.key}: obligatorio`);
      continue;
    }
    if (f.kind === "number" || f.kind === "integer") {
      const n = Number(text);
      if (!Number.isFinite(n) || (f.kind === "integer" && !Number.isInteger(n))) {
        errors.push(`${f.key}: número ${f.kind === "integer" ? "entero " : ""}no válido`);
      } else value[f.key] = n;
    } else if (f.kind === "json") {
      try {
        value[f.key] = JSON.parse(text) as Json;
      } catch {
        errors.push(`${f.key}: JSON no válido`);
      }
    } else value[f.key] = text;
  }
  return { value, errors };
}
