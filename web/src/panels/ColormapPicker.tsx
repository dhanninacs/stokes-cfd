/**
 * The colour-map picker: a button that shows the map as it is drawn (a gradient strip and its name), opening a
 * list in which every map is a strip too - a name does not say what a map looks like (ParaView's and EnSight's
 * palette choosers show the colours). Diverging maps are marked, since they centre on zero; Reverse reads the
 * map from the other end. The settings are the legend's (`legendModel`), written by the caller.
 */
import { useRef, useState } from "react";
import { ChevronDown, Eye } from "lucide-react";
import { Popover } from "../components/Menu";
import { Switch } from "../components/ui";
import { COLORMAPS, COLORMAP_IDS, gradientCssFor, type ColormapId } from "../state/colormap";
import "./fieldPicker.css";

/** The list's two groups: a sequential map runs low to high; a diverging one is centred on zero when the range spans it. */
const GROUPS = [
  { name: "Sequential", diverging: false },
  { name: "Diverging · centred on 0", diverging: true },
] as const;

export interface ColormapPickerProps {
  map: ColormapId;
  /** The map follows the field; `map` is what that gives now. */
  auto: boolean;
  reverse: boolean;
  disabled?: boolean;
  /** `null`: follow the field. */
  onMap: (map: ColormapId | null) => void;
  onReverse: (reverse: boolean) => void;
  ws: string;
}

export default function ColormapPicker({ map, auto, reverse, disabled = false, onMap, onReverse, ws }: ColormapPickerProps) {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const choose = (id: ColormapId | null) => {
    onMap(id);
    setOpen(false);
  };
  return (
    <>
      <button
        ref={button}
        type="button"
        className="field-picker-button colormap-button no-drag"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`Colour map: ${auto ? "automatic, " : ""}${COLORMAPS[map].label}${reverse ? ", reversed" : ""}`}
        disabled={disabled}
        onClick={() => setOpen(!open)}
        data-ws={ws}
      >
        <span className="colormap-strip" style={{ background: gradientCssFor(map, reverse, "to right") }} aria-hidden="true" />
        <span className="field-picker-title">{COLORMAPS[map].label}</span>
        {auto && <span className="colormap-auto-tag">Auto</span>}
        <ChevronDown size={13} aria-hidden="true" />
      </button>
      <Popover open={open} anchor={button} onClose={() => setOpen(false)} role="dialog" label="Choose a colour map" className="field-picker colormap-picker">
        <div className="field-picker-list" role="listbox" aria-label="Colour maps">
          <button type="button" role="option" aria-selected={auto} className="colormap-auto" data-name="auto" onClick={() => choose(null)}>
            <span className="colormap-auto-title">Automatic</span>
            <span className="colormap-auto-note">Each quantity has its own map</span>
          </button>
          {GROUPS.map((group) => (
            <div key={group.name} className="field-picker-group" role="group" aria-label={group.name}>
              <div className="field-picker-group-name">{group.name}</div>
              <div className="colormap-grid">
                {COLORMAP_IDS.filter((id) => COLORMAPS[id].diverging === group.diverging).map((id) => (
                  <button key={id} type="button" role="option" aria-selected={!auto && id === map} className="colormap-card" data-name={id} data-current={(auto && id === map) || undefined} onClick={() => choose(id)}>
                    <span className="colormap-strip" style={{ background: gradientCssFor(id, reverse, "to right") }} aria-hidden="true" />
                    <span className="colormap-name">
                      {COLORMAPS[id].label}
                      {COLORMAPS[id].cvdSafe === true && (
                        <span className="colormap-cvd" title="Reads the same to the common kinds of colour blindness">
                          <Eye size={11} aria-label="Colour-blind safe" />
                        </span>
                      )}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
        <div className="colormap-reverse">
          <Switch checked={reverse} label="Reverse" description="Read the map from the other end" onChange={onReverse} />
        </div>
      </Popover>
    </>
  );
}
