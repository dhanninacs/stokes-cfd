/**
 * "Related ▾" on the context toolbar (ADR-0022 §6.4, T-051): find faces like the ones picked, and find
 * faces by where they are (an end of the body), by area and by the body's name.
 *
 * §6.4's interaction: **a click adds the matches to the pick and Shift-click replaces them. The
 * hover preview is NOT built** (board row T-051 — the overlay takes no provisional set), so this
 * comment does not claim it. The relations are `tag.related`, which needs the picked faces as members;
 * the ends and the area range are `geometry.faces` on the picked bodies, and the name is `tag.by_name`.
 * With bodies picked the relations between faces are greyed with the reason, Same colour and By name pick
 * bodies, and a search that answers faces moves the pick to Face.
 *
 * The rules (which relations exist, what a click does, how the answer becomes pick items) live in
 * `related.ts` as pure functions and are tested without a renderer; this hook only issues the call
 * and previews the answer.
 */

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import type { TagRegionMember } from "../api/types";
import { faceCountFor, useStore } from "../state/store";
import { Menu, type MenuItemSpec } from "../components/Menu";
import { PromptDialog } from "../components/PromptDialog";
import {
  BODY_ENDS,
  MAX_SEARCH_BODIES,
  RELATED_RELATIONS,
  areaRange,
  namePattern,
  relatedHow,
  relatedItems,
  relatedSummary,
  type RelatedRelation,
} from "./related";

export interface RelatedMenu {
  /** Open the menu from a press on `button`. */
  open(button: HTMLElement): void;
  /** True when there is something to relate: render the button enabled. */
  ready: boolean;
  /** The menu: render it next to the button. */
  menu: ReactNode;
}

/** What `tag.related` answers. */
interface RelatedAnswer {
  members: TagRegionMember[];
  count: number;
  relation: string;
}

/** The bodies of the live pick: the picked ones, else the owners of the picked faces. The sample part has no node. */
function pickedBodies(): string[] {
  const { bodies, faces } = useStore.getState().picked;
  const owners = bodies.length > 0 ? bodies : Object.keys(faces).filter((part) => faces[part]!.length > 0);
  return owners.filter((id) => id !== "@sample");
}

/** The faces of one body that pass a `geometry.faces` filter, every page of them. */
async function facesWhere(part: string, where: Record<string, unknown>): Promise<number[]> {
  const ids: number[] = [];
  for (;;) {
    const reply = (await useStore.getState().execute("geometry.faces", { part, where, limit: 5000, offset: ids.length }, { silent: true })) as { count: number; faces: { id: number }[] };
    for (const face of reply.faces) ids.push(face.id);
    if (ids.length >= reply.count || reply.faces.length === 0) return ids;
  }
}

/** The members of the live pick, which is what `tag.related` takes: whole bodies, or faces. */
function pickedMembers(): TagRegionMember[] {
  const picked = useStore.getState().picked;
  if (picked.bodies.length > 0) return pickedBodies().map((part) => ({ part, faces: "all" }));
  const members: TagRegionMember[] = [];
  for (const [part, faces] of Object.entries(picked.faces)) {
    if (faces.length === 0) continue;
    // Contiguous runs become ranges, so a 500-face pick is a few numbers rather than a long list.
    const sorted = [...faces].sort((a, b) => a - b);
    const ranges: [number, number][] = [];
    let start = sorted[0];
    let previous = sorted[0];
    for (const id of sorted.slice(1)) {
      if (id === previous + 1) {
        previous = id;
        continue;
      }
      ranges.push([start, previous]);
      start = id;
      previous = id;
    }
    ranges.push([start, previous]);
    members.push({ part, faces: ranges });
  }
  return members;
}

const bodyCount = (n: number): string => `${n} ${n === 1 ? "body" : "bodies"}`;

export function useRelatedMenu(): RelatedMenu {
  const anchor = useRef<HTMLElement | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  /** The search whose text is being asked for, and whether its answer replaces the pick (Shift). */
  const [asking, setAsking] = useState<{ what: "area" | "name"; how: "add" | "replace" } | null>(null);
  const bodyPick = useStore((s) => s.picked.bodies.length > 0);
  // Whether Shift is held when an entry is chosen. §6.4 says a Shift-click replaces while a plain
  // click adds, and the shared `Menu` calls `onSelect()` without an event — so the modifier is read
  // from the keyboard while the menu is open rather than by changing a component every menu uses.
  const shiftHeld = useRef(false);
  useEffect(() => {
    if (!open) return;
    const down = (e: KeyboardEvent) => {
      if (e.key === "Shift") shiftHeld.current = true;
    };
    const up = (e: KeyboardEvent) => {
      if (e.key === "Shift") shiftHeld.current = false;
    };
    const reset = () => {
      shiftHeld.current = false;
    };
    document.addEventListener("keydown", down, true);
    document.addEventListener("keyup", up, true);
    // A pointer press is the other way Shift arrives (a Shift-click inside the menu); the event
    // carries the modifier even when no key event fired first.
    const down2 = (e: PointerEvent) => {
      shiftHeld.current = e.shiftKey;
    };
    document.addEventListener("pointerdown", down2, true);
    window.addEventListener("blur", reset);
    return () => {
      document.removeEventListener("keydown", down, true);
      document.removeEventListener("keyup", up, true);
      document.removeEventListener("pointerdown", down2, true);
      window.removeEventListener("blur", reset);
    };
  }, [open]);

  const openMenu = (button: HTMLElement) => {
    anchor.current = button;
    if (pickedMembers().length === 0) {
      useStore.getState().pushToast("info", "Pick faces or bodies first, then ask what is related.");
      return;
    }
    shiftHeld.current = false;
    setOpen(true);
  };

  /** The matches for a relation, or null when the server refused or nothing matched. */
  const find = useCallback(async (relation: RelatedRelation): Promise<TagRegionMember[] | null> => {
    const state = useStore.getState();
    if (state.client === null) return null;
    const members = pickedMembers();
    if (members.length === 0) return null;
    try {
      const answer = await state.execute(
        "tag.related",
        { members, relation: relation.id, parts: null, tolerance: null },
        { silent: true },
      );
      const found = (answer as RelatedAnswer).members ?? [];
      return found.length > 0 ? found : null;
    } catch (err) {
      return null;
    }
  }, []);

  /** Commit a relation's matches to the pick: add on a click, replace on a Shift-click (§6.4). */
  const commit = async (relation: RelatedRelation, shift: boolean) => {
    if (busy) return;
    setBusy(true);
    try {
      const found = await find(relation);
      if (found === null) {
        useStore.getState().pushToast("info", `Nothing related by ${relation.label.toLowerCase()}.`);
        return;
      }
      const s = useStore.getState();
      if (s.picked.bodies.length > 0) {
        // Bodies were picked, so whole bodies join them.
        s.pickMany(found.map((m) => ({ part: m.part })), relatedHow(shift));
        s.pushToast("ok", bodyCount(found.length));
        return;
      }
      const items = relatedItems(found, (part) => faceCountFor(s.geometry, part));
      if (items.length === 0) return;
      s.pickMany(items, relatedHow(shift));
      s.pushToast("ok", relatedSummary(items));
    } finally {
      setBusy(false);
      setOpen(false);
    }
  };

  /** Pick the faces of the picked bodies that pass a filter; the reason in words when it cannot. */
  const pickWhere = async (where: Record<string, unknown>, how: "add" | "replace"): Promise<string | null> => {
    const before = useStore.getState().picked;
    const bodies = pickedBodies();
    if (bodies.length === 0) return "Pick faces or bodies first";
    if (bodies.length > MAX_SEARCH_BODIES) return `Pick ${MAX_SEARCH_BODIES} bodies or fewer`;
    let found: { part: string; faces: number[] }[];
    try {
      found = await Promise.all(bodies.map(async (part) => ({ part, faces: await facesWhere(part, where) })));
    } catch (err) {
      return (err as Error).message;
    }
    const s = useStore.getState();
    if (s.picked !== before) return null; // the pick moved on while the server worked
    const items = found.filter((item) => item.faces.length > 0);
    if (items.length === 0) return "No face of the picked bodies matches";
    s.pickMany(items, how, "face");
    s.pushToast("ok", relatedSummary(items));
    return null;
  };

  const pickEnd = async (end: string, how: "add" | "replace") => {
    const problem = await pickWhere({ at: end }, how);
    if (problem !== null) useStore.getState().pushToast("info", `${problem}.`);
  };

  /** Pick the bodies whose name matches: bodies in body mode, all their faces in face mode. */
  const pickNamed = async (text: string, how: "add" | "replace"): Promise<string | null> => {
    let members: TagRegionMember[];
    try {
      members = ((await useStore.getState().execute("tag.by_name", { pattern: namePattern(text) }, { silent: true })) as { members: TagRegionMember[] }).members;
    } catch (err) {
      return (err as Error).message;
    }
    if (members.length === 0) return "No body has that name";
    const s = useStore.getState();
    if (s.pickMode === "face") {
      const items = relatedItems(members, (part) => faceCountFor(s.geometry, part));
      if (items.length === 0) return "Those bodies have no faces to pick yet";
      s.pickMany(items, how);
      s.pushToast("ok", relatedSummary(items));
    } else {
      s.pickMany(members.map((m) => ({ part: m.part })), how, "body");
      s.pushToast("ok", bodyCount(members.length));
    }
    return null;
  };

  const submit = async (text: string): Promise<string | null> => {
    if (asking === null) return null;
    let problem: string | null;
    if (asking.what === "name") problem = await pickNamed(text, asking.how);
    else {
      const range = areaRange(text);
      problem = typeof range === "string" ? range : await pickWhere({ ...range }, asking.how);
    }
    if (problem === null) setAsking(null);
    return problem;
  };

  const items: MenuItemSpec[] = [
    ...RELATED_RELATIONS.map((relation): MenuItemSpec => {
      const facesOnly = bodyPick && relation.id !== "same_color";
      return {
        id: relation.id,
        label: relation.label,
        ...(facesOnly ? { description: "Pick faces first: this compares faces" } : { hint: relation.detail }),
        disabled: busy || facesOnly,
        onSelect: () => void commit(relation, shiftHeld.current),
      };
    }),
    { type: "separator", id: "find" },
    {
      id: "end",
      label: "At an end",
      items: BODY_ENDS.map((end) => ({ id: end.id, label: end.label, description: end.detail, onSelect: () => void pickEnd(end.id, relatedHow(shiftHeld.current)) })),
    },
    { id: "area", label: "Area range…", description: "Faces of the picked bodies between two areas", onSelect: () => setAsking({ what: "area", how: relatedHow(shiftHeld.current) }) },
    { id: "name", label: "By name…", description: "Bodies whose name holds the text; * and ? stand for any letters", onSelect: () => setAsking({ what: "name", how: relatedHow(shiftHeld.current) }) },
  ];

  return {
    open: openMenu,
    ready: pickedMembers().length > 0,
    menu: (
      <>
        <Menu
          open={open}
          anchor={anchor}
          onClose={() => setOpen(false)}
          items={items}
          label="Find related faces"
          placement="bottom-start"
        />
        <PromptDialog
          open={asking !== null}
          title={asking?.what === "name" ? "Pick by name" : "Pick by area"}
          label={asking?.what === "name" ? "Name" : "Area range"}
          placeholder={asking?.what === "name" ? "bolt" : "5 to 20 mm^2"}
          confirmLabel="Pick"
          onCancel={() => setAsking(null)}
          onSubmit={submit}
        />
      </>
    ),
  };
}
