import type { CSSProperties } from "react";
import { money } from "../lib/sheet";

const sum = (cents: number[]) => cents.reduce((a, b) => a + b, 0);

/**
 * Las dos tintas de un cruce, una sobre otra. El lado mayor fija el largo y el menor se mide contra él,
 * así que los bordes coinciden solo si los valores coinciden. Entre renglones la escala es de raíz
 * cuadrada: un pago enorme no borra a los pequeños.
 */
export function Plot({ bank, sales, scale }: { bank: number[]; sales: number[]; scale: number }) {
  const whole = Math.max(sum(bank), sum(sales));
  return (
    <span className="plot" style={{ width: `${Math.max(Math.sqrt(whole / scale) * 100, 3)}%` }} aria-hidden="true">
      <Ink side="bank" cents={bank} whole={whole} />
      <Ink side="sales" cents={sales} whole={whole} />
    </span>
  );
}

function Ink({ side, cents, whole }: { side: "bank" | "sales"; cents: number[]; whole: number }) {
  return (
    <span className={`ink ink-${side}`} style={{ width: `${(sum(cents) / whole) * 100}%` }}>
      {cents.map((value, index) => (
        <i key={index} style={{ flexGrow: value }} />
      ))}
    </span>
  );
}

/** Los dos totales, su diferencia y la misma barra de los renglones a todo el ancho. */
export function Totals({ bank, sales }: { bank: number; sales: number }) {
  const figures = [
    ["Banco", money(bank), "bank-text"],
    ["Ventas", money(sales), "sales-text"],
    ["Diferencia", money(Math.abs(bank - sales)), ""],
  ];
  // La cifra más larga limita el tamaño de la letra: así cabe en cualquier pantalla.
  const longest = Math.max(...figures.map(([, text]) => text.length));
  return (
    <div className="totals" style={{ "--longest": longest } as CSSProperties}>
      <dl>
        {figures.map(([name, text, color]) => (
          <div key={name}>
            <dt className={color}>{name}</dt>
            <dd className="total">{text}</dd>
          </div>
        ))}
      </dl>
      <Plot bank={[bank]} sales={[sales]} scale={Math.max(bank, sales)} />
    </div>
  );
}
