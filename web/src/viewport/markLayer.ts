/**
 * Labelled points in the viewport (the minimum and maximum of a field): a dot per mark in the accent colour, drawn
 * over the model because the point may lie on a cut inside it, and the place each one's label goes on screen.
 *
 * The label is HTML, as the measurement's is (`MeasureReadout.tsx`): the layer projects the points after each drawn
 * frame and reports only a change, so a still view costs nothing. A point behind the camera has no label.
 */
import * as THREE from "three";

export interface Mark {
  id: string;
  label: string;
  caption: string;
  point: readonly [number, number, number];
}

/** A label's place, in CSS pixels of the viewport. */
export interface PlacedMark {
  id: string;
  label: string;
  caption: string;
  x: number;
  y: number;
}

/** The dot's size, CSS pixels, and how far above it the label sits. */
const DOT = 9;
const LABEL_RISE = 26;
/** After the parts, their edges, the streamlines and the plot line. */
const MARK_ORDER = 6;

/** Where the labels go for a camera: the projection alone, so it can be tested without a renderer. */
export function placeMarks(marks: readonly Mark[], camera: THREE.Camera, width: number, height: number): PlacedMark[] {
  const out: PlacedMark[] = [];
  const at = new THREE.Vector3();
  for (const mark of marks) {
    at.set(mark.point[0], mark.point[1], mark.point[2]).project(camera);
    if (!(at.z >= -1 && at.z <= 1) || Math.abs(at.x) > 1 || Math.abs(at.y) > 1) continue;
    const y = ((1 - at.y) / 2) * height;
    out.push({ id: mark.id, label: mark.label, caption: mark.caption, x: ((at.x + 1) / 2) * width, y: y - LABEL_RISE < 0 ? y + LABEL_RISE : y - LABEL_RISE });
  }
  return out;
}

export class MarkLayer {
  /** Called with the labels' places when they changed. */
  onPlaced: (marks: readonly PlacedMark[]) => void = () => undefined;
  private readonly material: THREE.PointsMaterial;
  private dots: THREE.Points | null = null;
  private marks: readonly Mark[] = [];
  private sent = "";

  constructor(
    private readonly scene: THREE.Scene,
    accent: THREE.ColorRepresentation,
  ) {
    this.material = new THREE.PointsMaterial({ color: new THREE.Color(accent), size: DOT, sizeAttenuation: false, transparent: true, depthTest: false, depthWrite: false, toneMapped: false });
  }

  /** The objects, for a frame (an export) that hides what is not the model. */
  get objects(): THREE.Object3D[] {
    return this.dots === null ? [] : [this.dots];
  }

  set(marks: readonly Mark[]): void {
    this.clear();
    this.marks = marks;
    if (marks.length === 0) return;
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(marks.flatMap((m) => [...m.point])), 3));
    const dots = new THREE.Points(geometry, this.material);
    dots.name = "marks";
    dots.renderOrder = MARK_ORDER;
    dots.frustumCulled = false;
    this.scene.add(dots);
    this.dots = dots;
  }

  setAccent(accent: THREE.ColorRepresentation): void {
    this.material.color.set(accent);
  }

  /** After a drawn frame: tell where the labels belong, when that changed. */
  report(camera: THREE.Camera, width: number, height: number): void {
    if (this.marks.length === 0 && this.sent === "") return;
    const placed = placeMarks(this.marks, camera, width, height);
    const key = placed.map((m) => `${m.id}|${m.label}|${Math.round(m.x * 2)}|${Math.round(m.y * 2)}`).join(";");
    if (key === this.sent) return;
    this.sent = key;
    this.onPlaced(placed);
  }

  dispose(): void {
    this.clear();
    this.material.dispose();
  }

  private clear(): void {
    if (this.dots === null) return;
    this.scene.remove(this.dots);
    this.dots.geometry.dispose();
    this.dots = null;
  }
}
