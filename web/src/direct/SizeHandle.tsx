/**
 * The handle of a feature's size on the body (ADR-0065): an arrow where the fillet, the pulled face, the hole or
 * the wall is, and its value in a field that takes a number or a formula ("t / 5"). Drag the arrow and let go, or
 * type and press Enter: one `parameter.set`, one undo step, and the body is there again in a fraction of a second.
 *
 * It shows for a picked body whose last feature has one main size (`sizeModel.ts`), where the run says the feature
 * is (`operation.info`'s `report.handle`). An extrude keeps the Pull handle (`DirectLayer.tsx`), whose look and
 * manners this one shares.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { useStore } from "../state/store";
import { currentScene } from "../viewport/scene";
import { operationOf } from "../panels/bodySteps";
import { takePullFocus } from "./ghostState";
import type { Vec3 } from "./plane";
import { depthLabel, depthText } from "./pull";
import { handleOf, sizeFromDrag, sizeOf, typedSize } from "./sizeModel";
import "./direct.css";

const ARROW_PX = 40;

interface Placed {
  base: [number, number];
  tip: [number, number];
  /** Pixels one millimetre along the arrow moves on screen. */
  axis: [number, number];
}

/** The arrow on screen, or null while the scene cannot place it. */
function place(at: Vec3, along: Vec3, host: DOMRect): Placed | null {
  const scene = currentScene();
  const size = Math.hypot(...along);
  const a = scene?.worldToClient(at) ?? null;
  const b = scene?.worldToClient([0, 1, 2].map((k) => at[k]! + along[k]! / size / 1000) as Vec3) ?? null;
  if (a === null || b === null) return null;
  const moved: [number, number] = [b.x - a.x, b.y - a.y];
  const length = Math.hypot(...moved);
  // Looking straight along it, the arrow points up the screen and a drag up still pulls.
  const dir = length > 0.05 ? [moved[0] / length, moved[1] / length] : [0, -1];
  const base: [number, number] = [a.x - host.left, a.y - host.top];
  return { base, tip: [base[0] + dir[0]! * ARROW_PX, base[1] + dir[1]! * ARROW_PX], axis: length > 0.05 ? moved : [0, -Math.max(length, 1)] };
}

export default function SizeHandle() {
  const tree = useStore((s) => s.tree);
  const execute = useStore((s) => s.execute);
  const part = useStore((s) => (s.pickMode === "body" && s.picked.bodies.length === 1 ? s.picked.bodies[0]! : null));
  const blocked = useStore((s) => s.sketch !== null || s.operationCard !== null || s.measureMode || s.paintMode);
  const info = useMemo(() => (part === null || blocked ? null : sizeOf(operationOf(tree, part))), [tree, part, blocked]);
  const opId = info?.opId ?? null;
  const [where, setWhere] = useState<{ at: Vec3; along: Vec3 } | null>(null);
  const [placed, setPlaced] = useState<Placed | null>(null);
  const [dragged, setDragged] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const host = useRef<HTMLDivElement | null>(null);
  const drag = useRef<{ x: number; y: number; moved: boolean; value: number } | null>(null);

  // Where the feature is moves with its run: asked again whenever the tree changes, which a run's end does.
  useEffect(() => {
    if (opId === null) {
      setWhere(null);
      setEditing(false);
      return;
    }
    let live = true;
    execute("operation.info", { op: opId }, { silent: true })
      .then((reply) => live && setWhere(handleOf(reply)))
      .catch(() => live && setWhere(null)); // gone meanwhile: no handle
    return () => {
      live = false;
    };
  }, [execute, opId, tree]);

  const recompute = useCallback(() => {
    const el = host.current;
    setPlaced(el === null || where === null ? null : place(where.at, where.along, el.getBoundingClientRect()));
  }, [where]);
  useEffect(() => {
    recompute();
    const scene = currentScene();
    if (scene === null || where === null) return;
    let frame = 0;
    const later = () => {
      if (frame === 0)
        frame = requestAnimationFrame(() => {
          frame = 0;
          recompute();
        });
    };
    const offView = scene.addViewListener(later);
    const offSource = scene.addSourceListener(later);
    window.addEventListener("resize", later);
    return () => {
      offView();
      offSource();
      window.removeEventListener("resize", later);
      cancelAnimationFrame(frame);
    };
  }, [recompute, where]);

  // A feature just made opens its field, so the size it started with is there to type over.
  useEffect(() => {
    if (opId !== null && placed !== null && takePullFocus(opId)) setEditing(true);
  }, [opId, placed]);
  // The value written shows until the tree has it.
  useEffect(() => setDragged(null), [info?.value]);

  if (info === null || placed === null) return <div ref={host} className="direct-layer" aria-hidden="true" />;

  const commit = (value: string) => {
    void execute("parameter.set", { node: info.opId, name: info.name, value }).catch(() => setDragged(null)); // `execute` raised the toast
  };
  const onPointerDown = (e: ReactPointerEvent<SVGGElement>) => {
    if (e.button !== 0 || info.expression !== null) return;
    e.stopPropagation();
    e.preventDefault();
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      /* a pointer the browser does not know drags without capture */
    }
    drag.current = { x: e.clientX, y: e.clientY, moved: false, value: info.value };
  };
  const onPointerMove = (e: ReactPointerEvent<SVGGElement>) => {
    const d = drag.current;
    if (d === null) return;
    if (Math.hypot(e.clientX - d.x, e.clientY - d.y) > 2) d.moved = true;
    if (!d.moved) return;
    d.value = sizeFromDrag(info, placed.axis, [e.clientX - d.x, e.clientY - d.y]);
    setDragged(d.value);
  };
  const onPointerUp = () => {
    const d = drag.current;
    drag.current = null;
    if (d === null) return;
    if (!d.moved) setEditing(true);
    else if (Math.abs(d.value - info.value) > 1e-9) commit(depthText(d.value));
  };
  const submit = (text: string) => {
    setEditing(false);
    const value = typedSize(text, info.signed === true);
    if (value !== null && value !== info.expression && value !== depthText(info.value)) commit(value);
  };

  const [bx, by] = placed.base;
  const [tx, ty] = placed.tip;
  const [ux, uy] = [(tx - bx) / ARROW_PX, (ty - by) / ARROW_PX];
  const head = `${tx},${ty} ${tx - ux * 11 - uy * 6},${ty - uy * 11 + ux * 6} ${tx - ux * 11 + uy * 6},${ty - uy * 11 - ux * 6}`;
  const shown = `${depthLabel(dragged ?? info.value)} mm`;
  const label = info.expression !== null ? `${info.expression} = ${shown}` : shown;
  const reach = Math.abs(ux) * (label.length * 3.5 + 10) + Math.abs(uy) * 11;
  const chip = { left: tx + ux * (8 + reach), top: ty + uy * (8 + reach) };

  return (
    <div ref={host} className="direct-layer" data-ws="size-handle">
      <svg className="direct-svg">
        <g className={`pull-arrow${info.expression === null ? "" : " locked"}${dragged === null ? "" : " dragging"}`} onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp}>
          <title>{info.expression === null ? `Drag to change the ${info.label.toLowerCase()}; click to type it` : `Follows ${info.expression}: click the value to change it`}</title>
          <line className="pull-hit" x1={bx} y1={by} x2={tx} y2={ty} />
          <line className="pull-shaft" x1={bx} y1={by} x2={tx - ux * 9} y2={ty - uy * 9} />
          <polygon className="pull-head" points={head} />
          <circle className="pull-base" cx={bx} cy={by} r={3.5} />
        </g>
      </svg>
      {editing ? (
        <input
          className="pull-field"
          style={chip}
          aria-label={`${info.label}, mm or a formula`}
          defaultValue={info.expression ?? depthLabel(info.value)}
          autoFocus
          spellCheck={false}
          data-ws="size-field"
          onFocus={(e) => e.target.select()}
          onBlur={(e) => submit(e.target.value)}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Enter") submit(e.currentTarget.value);
            else if (e.key === "Escape") setEditing(false);
          }}
        />
      ) : (
        <button type="button" className={`pull-chip${dragged === null ? "" : " dragging"}`} style={chip} title="Type a size: millimetres, or a formula" onClick={() => setEditing(true)} data-ws="size-chip">
          {label}
        </button>
      )}
    </div>
  );
}
