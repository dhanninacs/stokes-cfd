/** A body zone's own page in Full mode: its form, with its body outlined in the view. */
import ZoneForm from "./ZoneForm";
import { useZones } from "./useZones";

export default function ZoneCard({ zoneId }: { zoneId: string }) {
  const { zones, error } = useZones(zoneId);
  const zone = zones.find((z) => z.id === zoneId);
  if (error !== "") return <p className="task-warning-text">{error}</p>;
  return zone === undefined ? null : <ZoneForm zone={zone} />;
}
