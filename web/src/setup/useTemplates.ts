/** The set-up templates (`template.list`), asked when a component that offers them mounts. */
import { useEffect, useState } from "react";
import { useStore } from "../state/store";
import { readTemplates, type TemplateInfo } from "./templateModel";

const NONE: TemplateInfo[] = [];

export function useTemplates(): TemplateInfo[] {
  const execute = useStore((s) => s.execute);
  const connected = useStore((s) => s.connected);
  const [found, setFound] = useState<TemplateInfo[]>(NONE);
  useEffect(() => {
    if (!connected) return;
    let live = true;
    execute("template.list", {}, { silent: true })
      .then((reply) => live && setFound(readTemplates(reply)))
      .catch(() => undefined); // nothing to offer; `execute` has logged why
    return () => {
      live = false;
    };
  }, [execute, connected]);
  return found;
}
