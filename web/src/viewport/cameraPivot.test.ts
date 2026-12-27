import { describe, expect, it, vi } from "vitest";
import * as THREE from "three";
vi.mock("../app/prefs", () => ({ prefersReducedMotion: () => false }));
import { CameraRig } from "./camera";

// three's own OrbitControls, on a stand-in canvas: the property under test is what a real drag does to the view.
const canvas = () => {
  const doc = { addEventListener() {}, removeEventListener() {} };
  const node = { style: {}, ownerDocument: doc, clientWidth: 1900, clientHeight: 950, addEventListener() {}, removeEventListener() {}, getRootNode: () => node, setPointerCapture() {}, releasePointerCapture() {} };
  return node as unknown as HTMLCanvasElement;
};
const centre = new THREE.Vector3(2, 0.6, 0);
const car = [-2.4, 2.4].flatMap((x) => [-0.6, 0.6].flatMap((y) => [-1, 1].map((z) => new THREE.Vector3(x, y, z).add(centre))));

type Drive = { _rotateLeft(angle: number): void; _rotateUp(angle: number): void; dispatchEvent(event: { type: string }): void; enableDamping: boolean };
const controlsOf = (rig: CameraRig) => rig.controls as unknown as Drive;

function rigAt(ortho = false): CameraRig {
  const rig = new CameraRig(canvas());
  rig.setSize(1900, 950);
  rig.setContent(car, new THREE.Sphere(centre.clone(), 2.7));
  rig.setOrthographic(ortho);
  rig.fit(new THREE.Vector3(0.6, 0.4, 0.7).normalize());
  rig.update(1);
  controlsOf(rig).enableDamping = false;
  return rig;
}
const onScreen = (rig: CameraRig, at: THREE.Vector3) => {
  rig.camera.updateMatrixWorld();
  const p = at.clone().project(rig.camera);
  return new THREE.Vector2(p.x * 950, p.y * 475);
};
/** What a zoom to a cursor off the model leaves: the camera and its target slid sideways together. */
const slide = (rig: CameraRig, by: THREE.Vector3) => {
  rig.controls.target.add(by);
  rig.camera.position.add(by);
  rig.controls.update();
};
const turn = (rig: CameraRig) => {
  for (let i = 0; i < 30; i++) {
    controlsOf(rig)._rotateLeft(0.05);
    if (i % 3 === 0) controlsOf(rig)._rotateUp(0.01);
    rig.controls.update(); // as a pointer move does, before the frame
    rig.update(0.016);
  }
};

describe("an orbit turns about the centre of what is shown", () => {
  for (const ortho of [false, true]) {
    it(`keeps the model where it is on screen after the target left it, orthographic=${ortho}`, () => {
      const rig = rigAt(ortho);
      slide(rig, new THREE.Vector3(0.9, 0.3, 0.6));
      const before = onScreen(rig, centre);
      const heading = rig.getState().dir;
      controlsOf(rig).dispatchEvent({ type: "start" });
      expect(onScreen(rig, centre).distanceTo(before)).toBeLessThan(1e-6); // the press itself moves nothing
      turn(rig);
      expect(rig.getState().dir.angleTo(heading)).toBeGreaterThan(1);
      expect(onScreen(rig, centre).distanceTo(before)).toBeLessThan(0.5);
      expect(rig.camera.up.y).toBe(1);
    });
  }

  it("turns about the view's own centre when zoomed into a detail", () => {
    const rig = rigAt();
    const detail = new THREE.Vector3(4.2, 1.1, 0.5);
    rig.restore({ target: detail, dir: new THREE.Vector3(0.6, 0.4, 0.7).normalize(), span: 0.5 });
    controlsOf(rig).enableDamping = false;
    controlsOf(rig).dispatchEvent({ type: "start" });
    turn(rig);
    expect(rig.target.distanceTo(detail)).toBeLessThan(1e-9);
  });
});

describe("a card opening beside a view the user holds", () => {
  it("moves the picture with the free area and does not re-centre the model", () => {
    const rig = rigAt();
    rig.setFreeRect({ x: 0, y: 0, width: 1900, height: 950 });
    controlsOf(rig).dispatchEvent({ type: "start" });
    slide(rig, new THREE.Vector3(0.9, 0.3, 0.6));
    const before = onScreen(rig, centre);
    rig.setFreeRect({ x: 400, y: 0, width: 1500, height: 950 });
    const beside = onScreen(rig, centre);
    expect(beside.x - before.x).toBeCloseTo(200, 3);
    expect(beside.y - before.y).toBeCloseTo(0, 3);
    rig.setFreeRect({ x: 0, y: 0, width: 1900, height: 950 });
    expect(onScreen(rig, centre).distanceTo(before)).toBeLessThan(1e-3);
  });
});
