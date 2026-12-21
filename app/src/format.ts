const nf = new Intl.NumberFormat();

export const num = (n: number) => nf.format(n);

export function bytes(n: number | null | undefined): string {
  const b = n ?? 0;
  if (b >= 1024 ** 4) return `${(b / 1024 ** 4).toFixed(2)} TB`;
  if (b >= 1024 ** 3) return `${(b / 1024 ** 3).toFixed(1)} GB`;
  if (b >= 1024 ** 2) return `${(b / 1024 ** 2).toFixed(0)} MB`;
  if (b >= 1024) return `${(b / 1024).toFixed(0)} KB`;
  return `${b} B`;
}

export function speed(bps: number | null | undefined): string {
  if (!bps) return "";
  return `${((bps * 8) / 1e6).toFixed(1)} Mbit/s`;
}

export function duration(seconds: number): string {
  if (!isFinite(seconds) || seconds <= 0) return "";
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  return h ? `${h} h ${m} min` : m ? `${m} min` : "under a minute";
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export const pct = (part: number, whole: number) => (whole > 0 ? Math.min(100, (part / whole) * 100) : 0);

export const PART_NAMES: Record<string, string> = {
  original: "Originals",
  live: "Live Photo videos",
  edited: "Edited versions",
  alternative: "RAW / alternates",
};
