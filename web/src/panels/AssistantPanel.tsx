import { useCallback, useEffect, useRef, useState } from "react";
import { Bot, Download, Play, Send, Square, Trash2, Undo2 } from "lucide-react";
import { setFollow, useDock } from "../assistant/dockStore";
import { Button } from "../components/ui";
import { Note } from "../components/Note";
import { useStore } from "../state/store";
import {
  applyEvent,
  optionText,
  primaryAction,
  progressText,
  type ChatLine,
  type Download as DownloadProgress,
  type ModelsReply,
} from "../assistant/assistantModel";
import "./assistant.css";

/** The on-device assistant (ADR-0056): pick a small local model, download it once, start it, and
 * ask. The model drives Stokes through the same tools as the MCP connector; every change it makes
 * is an ordinary undoable command, and each tool call shows here as it happens. */
export default function AssistantPanel() {
  const execute = useStore((s) => s.execute);
  const client = useStore((s) => s.client);
  const [models, setModels] = useState<ModelsReply | null>(null);
  const [chosen, setChosen] = useState("");
  const [state, setState] = useState("idle");
  const [running, setRunning] = useState<string | null>(null);
  const [progress, setProgress] = useState<DownloadProgress | null>(null);
  const [lines, setLines] = useState<ChatLine[]>([]);
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [serverUrl, setServerUrl] = useState("");
  const [changes, setChanges] = useState(0);
  const follow = useDock((s) => s.follow);
  const bottom = useRef<HTMLDivElement>(null);

  const refresh = useCallback(() => {
    void execute("assistant.models", {}, { quiet: true })
      .then((r) => {
        const reply = r as ModelsReply;
        setModels(reply);
        setState(reply.state);
        setRunning(reply.endpoint?.model ?? null);
        const listed = (id: string | undefined) => (id !== undefined && reply.models.some((m) => m.id === id) ? id : undefined);
        setChosen((c) => listed(c) ?? listed(reply.endpoint?.model) ?? reply.suggested);
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [execute]);

  useEffect(refresh, [refresh]);

  useEffect(() => {
    if (client === null) return;
    return client.onEvent((event, data) => {
      if (!event.startsWith("assistant.")) return;
      setLines((l) => applyEvent(l, event, data));
      if (event === "assistant.download_progress") setProgress(data as unknown as DownloadProgress);
      if (event === "assistant.asked") setState("ask");
      if (event === "assistant.starting") setState("start");
      if (event === "assistant.ready") {
        setState("ready");
        setRunning(String(data.model ?? ""));
      }
      if (event === "assistant.asked") setChanges(0);
      if (event === "assistant.done") {
        setState("ready");
        void execute("assistant.status", {}, { quiet: true })
          .then((s) => setChanges(Number((s as { changes?: number | null }).changes ?? 0)))
          .catch(() => setChanges(0));
      }
      if (event === "assistant.stopped") {
        setRunning(null);
        setState("idle");
      }
      if (event === "assistant.downloaded" || event.endsWith("_failed")) {
        setProgress(null);
        refresh();
      }
    });
  }, [client, refresh, execute]);

  // A block, not an expression: recent Chromium returns a Promise from scrollIntoView, and React would
  // call that as the effect's cleanup ("l is not a function", a blank window).
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [lines]);

  const call = (name: string, params: Record<string, unknown> = {}) => {
    setError("");
    void execute(name, params).catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  };

  const model = models?.models.find((m) => m.id === chosen);
  // Connected to the user's own server: its model is not one of ours, so it is stopped here.
  const ownServer = running !== null && models !== null && !models.models.some((m) => m.id === running);
  const action = primaryAction(model, state, models?.runtime.installed ?? false, running);
  const ask = () => {
    const text = question.trim();
    if (!text) return;
    setQuestion("");
    call("assistant.ask", { question: text });
  };

  return (
    <div className="assistant-panel" data-ws="assistant">
      <div className="assistant-title">
        <Bot size={15} aria-hidden />
        <strong>Assistant</strong>
        <span className="muted">{running ? `on ${models?.models.find((m) => m.id === running)?.label ?? running}` : "on this computer"}</span>
      </div>
      <div className="assistant-setup">
        <label className="assistant-field">
          <span>Model</span>
          <span className="select-wrap">
            <select
              className="field"
              aria-label="Local model"
              value={chosen}
              disabled={state === "download" || state === "start"}
              onChange={(e) => setChosen(e.target.value)}
              data-ws="assistant-model"
            >
              {(models?.models ?? []).map((m) => (
                <option key={m.id} value={m.id}>
                  {optionText(m, models?.gpu_memory_gib ?? null)}
                </option>
              ))}
            </select>
          </span>
        </label>
        {model && (
          <Note className="muted text-[11.5px]" tip={`${model.params}, ${model.licence}. Files go to ${models?.folder ?? ""}.`}>
            {model.summary}
          </Note>
        )}
        <div className="assistant-actions">
          {ownServer && state !== "ask" && (
            <Button onClick={() => call("assistant.stop")} data-ws="assistant-disconnect">
              <Square size={14} /> Disconnect
            </Button>
          )}
          {action === "download" && (
            <Button onClick={() => call("assistant.download", { model: chosen })} data-ws="assistant-download">
              <Download size={14} /> Download
            </Button>
          )}
          {action === "start" && (
            <Button variant="primary" onClick={() => call("assistant.start", { model: chosen })} data-ws="assistant-start">
              <Play size={14} /> Start
            </Button>
          )}
          {action === "stop" && (
            <Button onClick={() => call("assistant.stop")} data-ws="assistant-stop">
              <Square size={14} /> Stop model
            </Button>
          )}
          {action === "busy" && (
            <Button onClick={() => call("assistant.cancel")} data-ws="assistant-cancel">
              <Square size={14} /> Cancel
            </Button>
          )}
          {model?.installed && running !== model.id && action !== "busy" && (
            <Button variant="ghost" title="Delete the downloaded file" onClick={() => call("assistant.remove", { model: chosen })}>
              <Trash2 size={14} /> Remove
            </Button>
          )}
        </div>
        <label className="assistant-follow" title="Show the stage, step and output of what the assistant is doing (meshing, solving, results)">
          <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} data-ws="assistant-follow" />
          Follow the assistant
        </label>
        {progress && <p className="assistant-progress" role="status">{progressText(progress)}</p>}
        {state === "start" && <p className="assistant-progress" role="status">Loading the model onto the GPU...</p>}
        <details className="assistant-own">
          <summary>Use my own server (LM Studio, Ollama, llama-server)</summary>
          <div className="assistant-own-row">
            <input className="field" placeholder="http://127.0.0.1:1234/v1" value={serverUrl} onChange={(e) => setServerUrl(e.target.value)} aria-label="Server URL" />
            <Button onClick={() => call("assistant.start", { base_url: serverUrl })} disabled={!serverUrl.trim()}>
              Connect
            </Button>
          </div>
        </details>
        {error && (
          <p className="assistant-alert" role="alert">
            {error}
          </p>
        )}
      </div>
      <div className="assistant-chat" aria-live="polite">
        {lines.length === 0 && (
          <Note className="muted assistant-hint" tip="Ask it to set up, mesh, run or read a case. Each step shows here and can be undone.">
            Ask for a set-up, mesh, run or result.
          </Note>
        )}
        {lines.map((l, i) =>
          l.kind === "tool" ? (
            <div key={i} className={`assistant-tool ${l.ok === false ? "is-error" : ""}`} title={l.detail}>
              <span className="assistant-tool-dot" data-state={l.ok === null ? "run" : l.ok ? "ok" : "err"} />
              {l.summary}
            </div>
          ) : (
            <p key={i} className={`assistant-line is-${l.kind}`}>
              {l.text}
            </p>
          ),
        )}
        {changes > 0 && state !== "ask" && (
          <Button
            variant="ghost"
            className="assistant-undo"
            title="Take back every change of the last answer (each one can be redone)"
            onClick={() => {
              setChanges(0);
              call("assistant.undo");
            }}
            data-ws="assistant-undo"
          >
            <Undo2 size={14} /> Undo its {changes} change{changes === 1 ? "" : "s"}
          </Button>
        )}
        <div ref={bottom} />
      </div>
      <div className="assistant-ask">
        <textarea
          className="field"
          rows={2}
          placeholder={running ? "Ask the assistant..." : "Start a model first"}
          value={question}
          disabled={!running || state === "ask"}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              ask();
            }
          }}
          aria-label="Question"
          data-ws="assistant-question"
        />
        <Button variant="primary" icon onClick={ask} disabled={!running || state === "ask" || !question.trim()} aria-label="Send">
          <Send size={14} />
        </Button>
      </div>
    </div>
  );
}
