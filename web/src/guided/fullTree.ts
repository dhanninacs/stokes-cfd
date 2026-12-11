/**
 * From a Guided step to the same settings in the full tree (`fullTreeModel.ts` says where and what): switch to
 * Full, show the tree, open the step's stage and select the step's node, as the Results card's More button does
 * for the Results panel.
 */
import { findByPath, useStore } from "../state/store";
import { useWorkspace } from "../workspace/store";
import type { GuidedStep } from "./guidedModel";
import { chooseMode } from "./modeStore";
import { arrangeFor } from "./treeToggle";
import { FULL_TREE, fullTreeNode } from "./fullTreeModel";

export { FULL_TREE, fullTreeNode } from "./fullTreeModel";

export function openInFullTree(step: GuidedStep["id"]): void {
  const target = FULL_TREE[step];
  chooseMode("full");
  arrangeFor("full");
  useStore.getState().setStage(target.stage);
  // After the stage change has settled (it opens the stage's groups and resets the dock's tabs): select the
  // step's node, and bring its settings forward in the Details pane, which shares a tab strip with the tree in a
  // narrow window. The layout is imported at the press, so this small module does not pull it in.
  void import("../workspace/Layout").then((layout) => {
    window.setTimeout(() => {
      const store = useStore.getState();
      const node = fullTreeNode(store.tree, step, findByPath);
      if (node === null) return;
      void store.select(node.id);
      layout.showPanel("details");
      useWorkspace.getState().setActiveTab("left", "details");
    }, SETTLE_MS);
  });
}

/** How long the stage change takes to open its groups and reset the dock, before the node is selected. */
const SETTLE_MS = 80;
