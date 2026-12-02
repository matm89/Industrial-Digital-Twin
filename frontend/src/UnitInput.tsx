import { useEffect, useState } from "react";
import {
  formatIn,
  preferredUnit,
  setPreferredUnit,
  toSI,
  type Quantity,
  type UnitDef,
} from "./units";

const parse = (t: string): number => (t.trim() === "" ? NaN : Number(t.replace(",", ".")));

/**
 * Campo numérico con selector de unidad. `value` y `onChange` van siempre en SI (texto);
 * el usuario ve y escribe en la unidad elegida. Sin magnitud es un campo de texto normal.
 */
export function UnitInput(props: {
  value: string;
  onChange: (si: string) => void;
  quantity?: Quantity;
  /** Diferencia (offset, ruido): se convierte sin desplazar el cero. */
  delta?: boolean;
  disabled?: boolean;
  placeholder?: string;
  className?: string;
  style?: React.CSSProperties;
}) {
  const { quantity: q, delta = false } = props;
  const [unit, setUnit] = useState<UnitDef | undefined>(() => (q ? preferredUnit(q) : undefined));
  const [text, setText] = useState(() => {
    const n = Number(props.value);
    return unit && props.value.trim() !== "" && Number.isFinite(n) ? formatIn(unit, n, delta) : props.value;
  });

  // Si el valor SI cambia desde fuera (restablecer, cambiar de tipo), se vuelve a mostrar.
  useEffect(() => {
    if (!unit) {
      setText(props.value);
      return;
    }
    const si = Number(props.value);
    if (props.value.trim() === "" || !Number.isFinite(si)) return;
    const typed = parse(text);
    if (Number.isFinite(typed) && toSI(unit, typed, delta) === si) return;
    setText(formatIn(unit, si, delta));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.value]);

  if (!q || !unit) {
    return (
      <input
        className={props.className}
        style={props.style}
        type="text"
        inputMode="decimal"
        value={props.value}
        disabled={props.disabled}
        placeholder={props.placeholder}
        onChange={(e) => props.onChange(e.target.value)}
      />
    );
  }

  const onText = (t: string) => {
    setText(t);
    const n = parse(t);
    // Texto no numérico: se pasa tal cual para que la validación del formulario lo señale.
    props.onChange(t.trim() === "" ? "" : Number.isFinite(n) ? String(toSI(unit, n, delta)) : t);
  };

  const onUnit = (id: string) => {
    const next = q.units.find((u) => u.id === id);
    if (!next) return;
    setUnit(next);
    setPreferredUnit(q, next);
    const si = Number(props.value);
    if (props.value.trim() !== "" && Number.isFinite(si)) setText(formatIn(next, si, delta));
  };

  return (
    <span className="unit-in">
      <input
        className={props.className}
        style={props.style}
        type="text"
        inputMode="decimal"
        value={text}
        disabled={props.disabled}
        placeholder={props.placeholder === undefined ? undefined : placeholderIn(props.placeholder, unit, delta)}
        onChange={(e) => onText(e.target.value)}
      />
      <select value={unit.id} disabled={props.disabled} onChange={(e) => onUnit(e.target.value)} title="Unidad">
        {q.units.map((u) => (
          <option key={u.id} value={u.id}>{u.label}</option>
        ))}
      </select>
    </span>
  );
}

function placeholderIn(ph: string, u: UnitDef, delta: boolean): string {
  const n = Number(ph);
  return ph.trim() !== "" && Number.isFinite(n) ? formatIn(u, n, delta) : ph;
}

