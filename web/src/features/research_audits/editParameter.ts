// The editor has already validated the JSON. Find top-level member boundaries
// without decoding numbers elsewhere in the metric, including integers above 2^53.
const tokens = /"(?:\\.|[^"\\])*"|[{}[\],]/g;
const memberKey = /^\s*("(?:\\.|[^"\\])*")\s*:\s*/;

function memberRange(source: string, key: string) {
  let depth = 0;
  let start = 0;
  let range: { start: number; end: number } | undefined;
  for (const { 0: token, index } of source.matchAll(tokens)) {
    if (depth === 1 && (token === "," || token === "}")) {
      const member = source.slice(start, index);
      const match = memberKey.exec(member);
      if (match && JSON.parse(match[1]) === key) {
        // JSON parsers use the last occurrence when a key appears twice.
        range = {
          start: start + match[0].length,
          end: start + member.trimEnd().length,
        };
      }
      start = index + 1;
    }
    if (token === "{" || token === "[") {
      if (depth === 0) start = index + 1;
      depth++;
    } else if (token === "}" || token === "]") {
      depth--;
    }
  }
  return range;
}

export function editParameter(
  source: string,
  path: readonly [key: string, child?: string],
  value: string | number | null,
): string {
  const [key, nested] = path;
  const range = memberRange(source, key);
  const current = range ? source.slice(range.start, range.end) : "";
  const replacement = nested
    ? editParameter(current.startsWith("{") ? current : "{}", [nested], value)
    : JSON.stringify(value);
  if (range)
    return source.slice(0, range.start) + replacement + source.slice(range.end);
  const close = source.lastIndexOf("}");
  const prefix = source.slice(0, close).trimEnd();
  const separator = prefix.endsWith("{") ? "" : ",";
  return `${prefix}${separator}\n  ${JSON.stringify(key)}: ${replacement}\n${source.slice(close)}`;
}
