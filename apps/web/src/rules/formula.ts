import { fieldLabel } from "../i18n/labels";
import type { Copy } from "../i18n/text";

export type Expr = { op: "constant"; value_mm: number } | { op: "field"; id: string }
  | { op: "scale"; factor: number; arg: Expr } | { op: "add" | "subtract"; left: Expr; right: Expr };

export function formula(expression: Expr, copy: Copy): string {
  switch (expression.op) {
    case "constant": return `${expression.value_mm} mm`;
    case "field": return fieldLabel(expression.id, copy);
    case "scale": return `${expression.factor} × (${formula(expression.arg, copy)})`;
    default: return `(${formula(expression.left, copy)} ${expression.op === "add" ? "+" : "−"} ${formula(expression.right, copy)})`;
  }
}
