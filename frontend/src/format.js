// The backend stores naive UTC timestamps. Add "Z" so the browser shows local time.
export function parseServerTime(iso) {
  if (!iso) return null;
  const hasZone = /[zZ]$|[+-]\d\d:\d\d$/.test(iso);
  const date = new Date(hasZone ? iso : `${iso}Z`);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatTime(iso) {
  const date = parseServerTime(iso);
  if (!date) return "";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function formatRs(value) {
  if (value === null || value === undefined) return "";
  return `Rs ${Number(value).toFixed(Number.isInteger(Number(value)) ? 0 : 2)}`;
}
