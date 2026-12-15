/**
 * The outlines of the refinement regions the viewport draws, set by the list that is on screen
 * (`panels/RefineRegions.tsx`) and emptied when it goes. Numbers the server worked out, six per segment, metres.
 */
import { create } from "zustand";

/** The shared empty set: a selector must never see a new array for "nothing". */
export const NO_OUTLINES: readonly number[] = [];

/** `segments`: the refinement regions; `fill`: what one of two fluids fills at the start (`panels/FreeSurfaceSetup.tsx`). */
export const useRefineOverlay = create<{ segments: readonly number[]; fill: readonly number[] }>(() => ({ segments: NO_OUTLINES, fill: NO_OUTLINES }));
