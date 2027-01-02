import { useEffect, useState } from "react";
import { apiDelete, apiPost, apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import Edge from "../../shared/components/Edge.jsx";
import {
  BackIcon,
  BulbIcon,
  ChevronIcon,
  EditIcon,
  PlusIcon,
  SearchIcon,
  ShieldIcon,
  StepsIcon,
  TrashIcon,
} from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import MemoryForm from "./MemoryForm.jsx";
import { KINDS, OFF_INTRO, addedOf, dayOf, stepsOf } from "./words.js";
import "../../shared/components/mailbox.css";
import "./memory.css";

const MENU = [
  ["rule", "memory", ShieldIcon],
  ["fact", "memory/facts", BulbIcon],
  ["playbook", "memory/playbooks", StepsIcon],
];
export const kindOf = (page) => MENU.find(([, path]) => path === page)?.[0] ?? "rule";

const LONG = 140; // characters; a longer text reads better as a text than as a heading

function Text({ memory }) {
  if (memory.kind !== "playbook")
    return <h2 className={memory.text.length > LONG || memory.text.includes("\n") ? "long" : ""}>{memory.text}</h2>;
  const steps = stepsOf(memory.text);
  return (
    <>
      <h2>{memory.title}</h2>
      {steps ? (
        <ol>
          {steps.map((step, i) => <li key={i}><span aria-hidden="true">{step.number}</span>{step.words}</li>)}
        </ol>
      ) : <p className="steps">{memory.text}</p>}
    </>
  );
}

// What Autobot was taught, like a mailbox: the three kinds on top, a list, and the one that is open.
// `kind` is the one of them from the address.
export default function Memory({ kind, memories, go }) {
  const { loaded, configured, items, error, refresh } = memories;
  const [chosen, setChosen] = useState({}); // kind -> id of what is open in it
  const [mode, setMode] = useState("view"); // view, edit or new
  const [off, setOff] = useState(false); // whether the list shows what is turned off
  const [detail, setDetail] = useState(false); // whether a phone shows what is open instead of the list
  const [find, setFind] = useState("");
  const [last, setLast] = useState(null); // what the latest click led to

  const words = KINDS[kind];
  const mine = items.filter((m) => m.kind === kind).sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
  const turnedOff = mine.filter((m) => !m.active);
  const word = find.trim().toLowerCase();
  const shown = off
    ? turnedOff
    : mine.filter((m) => m.active && [m.title, m.use_when, m.text].some((text) => text?.toLowerCase().includes(word)));
  const current = shown.find((m) => m.id === chosen[kind]) ?? shown[0];
  const writing = mode === "new" || (mode === "edit" && current);
  const isOpen = mode === "new" || (detail && current !== undefined);

  const choose = (id, of = kind) => setChosen((before) => ({ ...before, [of]: id }));
  // What is open stays open when something new arrives above it.
  useEffect(() => {
    if (current && !word && current.id !== chosen[kind]) choose(current.id);
  });
  useEffect(() => {
    setMode("view");
    setOff(false);
    setDetail(false);
    setFind("");
    setLast(null);
  }, [kind]);

  function look(id) {
    choose(id);
    setMode("view");
    setDetail(true);
    setLast(null);
  }
  function showOff(next) {
    setOff(next);
    setMode("view");
    setFind("");
    setLast(null);
  }
  function add() {
    setMode("new");
    setOff(false);
    setLast(null);
  }

  // Says what happened above the list, with a way back. What `action` returns is done once the list is new.
  async function run(action, text, undo) {
    try {
      const after = await action();
      await refresh();
      after?.();
      setLast({ text, undo });
    } catch (e) {
      setLast({ text: e.message, bad: true });
      await refresh();
    }
  }
  // It leaves the list, so the next one in it opens.
  function leave(memory) {
    const at = shown.indexOf(memory);
    choose((shown[at + 1] ?? shown[at - 1])?.id);
    setDetail(false);
  }
  const back = (memory, id = memory.id) => {
    choose(id, memory.kind);
    setOff(!memory.active);
  };
  const turn = (memory) =>
    run(
      async () => {
        await apiPut(`/memories/${memory.id}/active`, { active: !memory.active });
        leave(memory);
      },
      `${words.one} turned ${memory.active ? "off" : "on"}`,
      () => run(async () => {
        await apiPut(`/memories/${memory.id}/active`, { active: memory.active });
        return () => back(memory);
      }, "Undone"),
    );
  const remove = (memory) =>
    run(
      async () => {
        await apiDelete(`/memories/${memory.id}`);
        leave(memory);
      },
      `${words.one} deleted`,
      () => run(async () => {
        const { id } = await apiPost("/memories", memory);
        if (!memory.active) await apiPut(`/memories/${id}/active`, { active: false });
        return () => back(memory, id);
      }, "Undone"),
    );
  async function save(form) {
    const saved = form.id ? await apiPut(`/memories/${form.id}`, form) : await apiPost("/memories", form);
    await refresh();
    choose(saved.id);
    setFind("");
    setMode("view");
    setDetail(true);
    setLast({ text: form.id ? "Saved" : `${words.one} added` });
  }

  const toList = () => {
    setDetail(false);
    setMode("view");
  };
  const bar = (title, actions) => (
    <div className="mail-bar">
      <button type="button" className="icon-button plain mail-back" onClick={toList} aria-label="Back to the list"
        title="Back to the list"><BackIcon /></button>
      <span>{title}</span>
      {actions}
    </div>
  );

  const list = (
    <div className="mail-list">
      <div className="mail-bar">
        {off ? (
          <>
            <button className="icon-button plain" onClick={() => showOff(false)} aria-label={`Back to ${words.many.toLowerCase()}`}
              title={`Back to ${words.many.toLowerCase()}`}><BackIcon /></button>
            <h2>Turned off</h2>
          </>
        ) : (
          <label className="memory-find">
            <SearchIcon />
            <input type="search" aria-label={`Search ${words.many.toLowerCase()}`}
              placeholder={`Search ${words.many.toLowerCase()}`} value={find} onChange={(e) => setFind(e.target.value)} />
          </label>
        )}
      </div>
      <div className="memory-rows">
        {shown.map((m) => (
          <button key={m.id} className="mail-row" aria-current={(m === current && mode !== "new") || undefined} onClick={() => look(m.id)}>
            <span>
              <b>{m.title || m.text}</b>
              {m.use_when && <span>{m.use_when}</span>}
            </span>
            <small>{dayOf(m)}</small>
          </button>
        ))}
        {!shown.length && (
          <p>{word ? "No results found" : off ? "Nothing is turned off" : `No ${words.many.toLowerCase()} turned on`}</p>
        )}
      </div>
      {!off && turnedOff.length > 0 && (
        <button className="memory-off" onClick={() => showOff(true)}>
          <span>Turned off</span> {turnedOff.length} <ChevronIcon />
        </button>
      )}
    </div>
  );

  const pane = (
    <div className="mail-pane with-bar memory-pane" key={writing ? mode : current?.id}>
      {writing ? (
        <MemoryForm memory={mode === "new" ? { kind, text: "" } : current} onSave={save} onCancel={toList}
          bar={(buttons) => bar(`${mode === "new" ? "New" : "Edit"} ${words.one.toLowerCase()}`, buttons)} />
      ) : current && (
        <>
          {bar(words.one, (
            <>
              <Button className="mail-switch" role="switch" aria-checked={current.active}
                title={current.active ? "Turn off" : "Turn on"} onClick={() => turn(current)}>
                {current.active ? "On" : "Off"}<i />
              </Button>
              <button className="icon-button plain" onClick={() => { setMode("edit"); setLast(null); }} aria-label="Edit" title="Edit">
                <EditIcon />
              </button>
              <Button className="icon-button plain" onClick={() => remove(current)} aria-label="Delete" title="Delete">
                <TrashIcon />
              </Button>
            </>
          ))}
          <article>
            <Text memory={current} />
            <dl>
              <div><dt>Used</dt><dd>{!current.active ? "Not while it’s off" : current.use_when ? `When: ${current.use_when}` : words.used}</dd></div>
              {addedOf(current) && <div><dt>Added</dt><dd>{addedOf(current)}</dd></div>}
            </dl>
          </article>
        </>
      )}
    </div>
  );

  return (
    <main className={`mail${isOpen ? " at-item" : ""}`}>
      <header>
        <p role="status" className={last?.bad ? "bad" : last ? "ok" : ""}>
          {last ? <>{!last.bad && "✓ "}{last.text}</> : off ? OFF_INTRO : words.intro}
          {last?.undo && <> <Button className="link" onClick={last.undo}>Undo</Button></>}
        </p>
      </header>
      {error && (
        <div className="notice error mail-offline" role="alert">
          <span>{error}</span>
          <Button onClick={refresh}>Try again</Button>
        </div>
      )}
      {loaded && !configured && <p className="notice">Off. Set DATABASE_URL in .env to let Autobot remember.</p>}
      {(configured || !loaded) && (
        <div className="mail-box">
          <nav aria-label="Memory and rules" className="memory-menu">
            {MENU.map(([key, path, Icon]) => (
              <PageLink key={key} to={path} go={go} aria-current={key === kind ? "page" : undefined}>
                <Icon /><span>{KINDS[key].many}</span>
                <small>{items.filter((m) => m.kind === key && m.active).length || ""}</small>
              </PageLink>
            ))}
          </nav>
          {configured && (
            <button className="primary memory-new" onClick={add} aria-label={`New ${words.one.toLowerCase()}`}>
              <PlusIcon /> <span>New {words.one.toLowerCase()}</span>
            </button>
          )}
          {!loaded ? (
            !error && <div className="mail-none"><Loader label="Loading" /></div>
          ) : !mine.length && mode !== "new" ? (
            <div className="mail-none">
              <h2>No {words.many.toLowerCase()} yet</h2>
              <p>Add one here, or tell Autobot in the chat, for example “Remember: {words.example.split("\n")[0].replace(/^1\. /, "")}”.</p>
            </div>
          ) : (
            <>
              {list}
              <Edge name="mail-list" label="Width of the list" least={220} most={560} normal={340} share={0.55} />
              {pane}
            </>
          )}
        </div>
      )}
    </main>
  );
}
