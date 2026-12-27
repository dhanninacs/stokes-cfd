/**
 * The whole mesh set-up kept under a name, and used again here or in another project (`mesh.recipe`,
 * `mesh.apply_recipe`; `stokes/mesh/recipe.py`). Using one replaces the set-up as one undo step.
 */
import { useRef, useState } from "react";
import { BookmarkPlus } from "lucide-react";
import { Menu, type MenuItemSpec } from "../components/Menu";
import { Button } from "../components/ui";
import { useStore } from "../state/store";
import { leftOutOf, recipeName, savedOf } from "./meshRecipeModel";

export default function MeshRecipes({ disabled }: { disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const refresh = useStore((s) => s.refresh);
  const [saved, setSaved] = useState<string[]>([]);
  const [menuOpen, setMenuOpen] = useState(false);
  const [name, setName] = useState<string | null>(null);
  const [said, setSaid] = useState({ text: "", bad: false });
  const anchor = useRef<HTMLButtonElement>(null);

  const run = async (method: string, params: Record<string, unknown>, done: (reply: unknown) => string): Promise<boolean> => {
    try {
      const reply = await execute(method, params, { silent: true });
      setSaid({ text: done(reply), bad: false });
      return true;
    } catch (err) {
      setSaid({ text: err instanceof Error ? err.message : String(err), bad: true });
      return false;
    }
  };
  const open = async () => {
    if (await run("mesh.recipe", {}, (reply) => (setSaved(savedOf(reply)), ""))) setMenuOpen(true);
  };
  const keep = async () => {
    const chosen = recipeName(name ?? "");
    if (chosen !== "" && (await run("mesh.recipe", { save: chosen }, () => `Kept as ${chosen}`))) setName(null);
  };
  const use = async (chosen: string) => {
    if (await run("mesh.apply_recipe", { recipe: chosen }, leftOutOf)) await refresh();
  };

  const items: MenuItemSpec[] = [
    { id: "keep", label: "Keep this set-up", description: "Settings, refinements and changes, under a name", onSelect: () => setName("") },
    ...saved.map((s) => ({ id: `use-${s}`, label: `Use ${s}`, description: "Replaces this mesh set-up; undo brings it back", onSelect: () => void use(s) })),
  ];
  return (
    <div className="flex flex-col gap-2" data-ws="mesh-recipes">
      <Button className="self-start" disabled={disabled} aria-haspopup="menu" aria-expanded={menuOpen} title="Keep this mesh set-up, or use one you kept" ref={anchor} onClick={() => (menuOpen ? setMenuOpen(false) : void open())}>
        <BookmarkPlus size={13} aria-hidden="true" /> Mesh recipes
      </Button>
      <Menu open={menuOpen} anchor={anchor} returnFocus={anchor} onClose={() => setMenuOpen(false)} items={items} label="Mesh recipes" />
      {name !== null && (
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void keep();
          }}
        >
          <input className="field" aria-label="Recipe name" placeholder="Name" maxLength={64} autoFocus value={name} onChange={(e) => setName(e.target.value)} data-ws="mesh-recipe-name" />
          <Button type="submit" disabled={recipeName(name) === ""}>
            Keep
          </Button>
        </form>
      )}
      {said.text !== "" && (
        <p role={said.bad ? "alert" : "status"} className={said.bad ? "task-warning-text" : "text-xs"} data-ws="mesh-recipe-said">
          {said.text}
        </p>
      )}
    </div>
  );
}
