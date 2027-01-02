/**
 * Says when the sign-in is done and when a machine of Stokes Cloud is ready or has ended, whatever is
 * open (ADR-0078). Asking for the status sends nothing; it has the server watch a machine an earlier
 * window left open.
 */
import { useEffect } from "react";
import { useStore } from "../state/store";
import { cloudNotice } from "./cloudModel";

export function useCloudNotices(): void {
  const client = useStore((s) => s.client);
  const connected = useStore((s) => s.connected);
  const execute = useStore((s) => s.execute);
  const pushToast = useStore((s) => s.pushToast);

  useEffect(() => {
    if (connected) void execute("service.status", {}, { silent: true }).catch(() => undefined);
  }, [connected, execute]);

  useEffect(() => {
    if (client === null) return;
    return client.onEvent((event, data) => {
      const notice = event === "service.changed" ? cloudNotice(data) : null;
      if (notice !== null) pushToast(notice.kind, notice.text);
    });
  }, [client, pushToast]);
}
