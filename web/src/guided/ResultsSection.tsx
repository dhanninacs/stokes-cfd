/**
 * One foldable section of the Results card, as an inspector draws it (Figma's design panel, ParaView's
 * Properties groups, Discovery's results panel): a header row with the section's name, a chevron and, while it
 * is folded, a one-line summary of what it holds, so a folded section still says how the picture is made.
 *
 * The fold is the card's (`open`, `onToggle`); this draws it. The body stays mounted while folded only when
 * `keepMounted` is set (a block that fetches on mount, such as the streams, keeps its answer).
 */
import { useId, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";

export default function ResultsSection({
  title,
  open,
  onToggle,
  summary = "",
  trailing,
  keepMounted = false,
  ws,
  children,
}: {
  title: string;
  open: boolean;
  onToggle: () => void;
  summary?: string;
  trailing?: ReactNode;
  keepMounted?: boolean;
  ws: string;
  children: ReactNode;
}) {
  const bodyId = useId();
  return (
    <section className="results-section" data-open={open} data-ws={ws}>
      <div className="results-section-head">
        <button type="button" className="results-section-toggle no-drag" aria-expanded={open} aria-controls={bodyId} onClick={onToggle}>
          <ChevronRight size={13} className="results-section-chevron" aria-hidden="true" />
          <span className="results-section-title">{title}</span>
          {!open && summary !== "" && <span className="results-section-summary">{summary}</span>}
        </button>
        {trailing}
      </div>
      {(open || keepMounted) && (
        <div id={bodyId} className="results-section-body" hidden={!open}>
          {children}
        </div>
      )}
    </section>
  );
}
