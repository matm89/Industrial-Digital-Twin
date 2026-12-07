// Formato textual de un NodeId OPC UA. Copia del backend (app/mapping/nodeid.py) para avisar
// mientras se escribe; el backend vuelve a validarlo al guardar.

export const NODEID_EXAMPLE = 'ns=3;s="DB_Twin"."Level"';

const UINT = /^\d+$/;
const GUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** null si el NodeId está bien formado; si no, qué falla y cómo escribirlo. */
export function nodeIdProblem(text: string): string | null {
  const value = text.trim();
  if (!value) return "El NodeId está vacío";
  const last = value.split(";").pop()?.trim() ?? "";
  const ident = last && !last.includes("=") ? last : "Variable";
  const hint = `escribe el NodeId completo, p. ej. ns=3;s=${ident} (el índice ns lo ves en UaExpert, atributo NodeId)`;
  if (!value.includes("=")) return `«${value}» no es un NodeId: falta el espacio de nombres y el tipo; ${hint}`;
  const parts = value.split(";");
  let hasNs = false;
  for (let n = 0; n < parts.length; n++) {
    const part = parts[n];
    const eq = part.indexOf("=");
    if (eq < 0) return `«${value}»: el fragmento «${part}» no tiene la forma clave=valor; ${hint}`;
    const key = part.slice(0, eq).trim();
    const val = part.slice(eq + 1);
    const tail = parts.slice(n + 1);
    if (key === "ns") {
      if (hasNs || !UINT.test(val.trim())) return `«${value}»: ns debe ser un número de espacio de nombres (ns=3)`;
      hasNs = true;
    } else if (key === "nsu") {
      if (hasNs || !val.trim()) return `«${value}»: nsu debe llevar la URI del espacio de nombres (nsu=urn:...)`;
      hasNs = true;
    } else if (key === "s") {
      return [val, ...tail].join(";").trim() ? null : `«${value}»: s= está vacío`;
    } else if (key === "i") {
      return UINT.test(val.trim()) && !tail.length ? null : `«${value}»: i= debe ser un número entero (i=1001)`;
    } else if (key === "g") {
      if (!GUID.test(val.trim())) return `«${value}»: g= debe ser un GUID`;
      return tail.length ? `«${value}»: sobra texto tras el GUID` : null;
    } else if (key === "b") {
      return val.trim() && !tail.length ? null : `«${value}»: b= está vacío`;
    } else {
      return `«${value}»: clave «${key}» desconocida; usa ns=, nsu= y luego i=, s=, g= o b=`;
    }
  }
  return `«${value}»: falta el identificador (s=..., i=..., g=... o b=...); ${hint}`;
}

/** DataType OPC UA → tipos de PLC del mapping que encajan (como el backend). */
const OPCUA_PLC_TYPES: Record<string, string[]> = {
  Boolean: ["BOOL"],
  Byte: ["BYTE"],
  UInt16: ["UINT", "WORD"],
  Int16: ["INT"],
  UInt32: ["UDINT", "DWORD"],
  Int32: ["DINT"],
  Float: ["REAL"],
  Double: ["REAL"],
};

export function compatiblePlcTypes(dataType: string | null | undefined): string[] {
  return OPCUA_PLC_TYPES[dataType ?? ""] ?? [];
}
