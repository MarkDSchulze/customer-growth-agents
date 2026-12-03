/**
 * Single-series horizontal bars: one validated hue (#0f8a75 on white), every bar labelled with
 * its value as text, hover/focus detail via the native title, and a screen-reader table.
 */
export function BarList({label, rows, format = v => String(v)}: {
  label: string; rows: {name: string; value: number; detail?: string}[]; format?: (v: number) => string;
}) {
  const max = Math.max(1, ...rows.map(r => r.value));
  return <figure className="barlist" aria-label={label}>
    <ul>{rows.map(r => <li key={r.name} title={r.detail ?? `${r.name}: ${format(r.value)}`}>
      <span className="bar-name">{r.name}</span>
      <span className="bar-track" aria-hidden><span className="bar-fill" style={{width: `${(r.value / max) * 100}%`}}/></span>
      <span className="bar-value">{format(r.value)}</span>
    </li>)}</ul>
    <table className="sr-only"><caption>{label}</caption><tbody>{rows.map(r =>
      <tr key={r.name}><th scope="row">{r.name}</th><td>{format(r.value)}</td></tr>)}</tbody></table>
  </figure>;
}
