// Markdown ligero para las respuestas del asistente: párrafos, negrita, código, listas, tablas, títulos y bloques de código.
import type { ReactNode } from "react";

function enLinea(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let k = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    if (t.startsWith("**")) out.push(<strong key={k++}>{t.slice(2, -2)}</strong>);
    else if (t.startsWith("`")) out.push(<code key={k++}>{t.slice(1, -1)}</code>);
    else out.push(<em key={k++}>{t.slice(1, -1)}</em>);
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const esSeparador = (l?: string) => !!l && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(l);
const esLista = (l: string) => /^\s*([-*•]|\d+[.)])\s+/.test(l);

export function Markdown({ text }: { text: string }) {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");   // CRLF (o \r suelto) de un PDF o de la web
  const blocks: ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];

    if (/^\s*```/.test(line)) {                       // bloque de código
      const cuerpo: string[] = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) cuerpo.push(lines[i++]);
      i++;
      blocks.push(<pre key={`pre-${i}`}>{cuerpo.join("\n")}</pre>);
      continue;
    }
    if (line.includes("|") && esSeparador(lines[i + 1])) {   // tabla
      const celdas = (r: string) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
      const cab = celdas(line);
      i += 2;
      const filas: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) filas.push(celdas(lines[i++]));
      blocks.push(
        <div key={`t-${i}`} className="md-tabla">
          <table>
            <thead><tr>{cab.map((h, j) => <th key={j}>{enLinea(h)}</th>)}</tr></thead>
            <tbody>{filas.map((f, r) => <tr key={r}>{cab.map((_, c) => <td key={c}>{enLinea(f[c] ?? "")}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }
    if (esLista(line)) {
      const numerada = /^\s*\d+[.)]/.test(line);
      const items: string[] = [];
      while (i < lines.length && esLista(lines[i])) items.push(lines[i++].replace(/^\s*([-*•]|\d+[.)])\s+/, ""));
      const lis = items.map((it, j) => <li key={j}>{enLinea(it)}</li>);
      blocks.push(numerada ? <ol key={`ol-${i}`}>{lis}</ol> : <ul key={`ul-${i}`}>{lis}</ul>);
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    if (h) { blocks.push(<div key={`h-${i}`} className="md-h">{enLinea(h[2])}</div>); i++; continue; }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) { blocks.push(<hr key={`hr-${i}`} />); i++; continue; }
    if (!line.trim()) { i++; continue; }

    const p: string[] = [];
    while (i < lines.length && lines[i].trim() && !esLista(lines[i]) && !/^#{1,4}\s/.test(lines[i]) && !/^\s*```/.test(lines[i])
      && !(lines[i].includes("|") && esSeparador(lines[i + 1]))) p.push(lines[i++]);
    if (!p.length) p.push(lines[i++]);   // una línea que ningún bloque reconoce va como párrafo: el bucle siempre avanza
    blocks.push(<p key={`p-${i}`}>{enLinea(p.join(" "))}</p>);
  }
  return <div className="md">{blocks}</div>;
}
