/** US dollars and durations as Stokes writes them beside a machine that costs by the hour. */

export function dollars(value: number): string {
  return `${value < 0 ? "-" : ""}US$${Math.abs(value).toFixed(2)}`;
}

export function duration(seconds: number): string {
  const minutes = Math.max(0, Math.round(seconds / 60));
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
}
