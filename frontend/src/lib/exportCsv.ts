const FORMULA_PREFIX_RE = /^[=+\-@\t\r]/;

/**
 * Neutralize spreadsheet formula injection on text cells while keeping genuine numbers intact.
 */
export function sanitizeCsvCell(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") {
    return Number.isFinite(value) ? String(value) : "";
  }
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  let text = typeof value === "string" ? value : JSON.stringify(value);
  if (FORMULA_PREFIX_RE.test(text)) {
    text = `'${text}`;
  }
  if (/[",\n\r]/.test(text)) {
    return `"${text.replace(/"/g, '""')}"`;
  }
  return text;
}

export function buildSafeCsvContent(
  columns: string[],
  rows: Record<string, unknown>[],
): string {
  const header = columns.map((col) => sanitizeCsvCell(col)).join(",");
  const lines = rows.map((row) => columns.map((col) => sanitizeCsvCell(row[col])).join(","));
  return [header, ...lines].join("\r\n");
}

export function buildSafeTsvContent(
  columns: string[],
  rows: Record<string, unknown>[],
): string {
  const sanitizeTab = (val: unknown): string => {
    if (val === null || val === undefined) return "";
    if (typeof val === "number") return Number.isFinite(val) ? String(val) : "";
    const str = String(val).replace(/[\t\r\n]+/g, " ");
    return FORMULA_PREFIX_RE.test(str) ? `'${str}` : str;
  };
  const header = columns.map((c) => sanitizeTab(c)).join("\t");
  const lines = rows.map((row) => columns.map((c) => sanitizeTab(row[c])).join("\t"));
  return [header, ...lines].join("\n");
}

export function triggerCsvDownload(
  filename: string,
  columns: string[],
  rows: Record<string, unknown>[],
): void {
  const csv = buildSafeCsvContent(columns, rows);
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener noreferrer";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
