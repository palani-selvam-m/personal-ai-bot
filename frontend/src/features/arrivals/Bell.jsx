import { useEffect, useRef, useState } from "react";
import Button from "../../shared/components/Button.jsx";
import { BellIcon, ReplyIcon } from "../../shared/components/Icons.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import { CHANNELS } from "./useArrivals.js";
import "./arrivals.css";

function when(at) {
  const date = new Date(at);
  const today = date.toDateString() === new Date().toDateString();
  return date.toLocaleString([], today ? { timeStyle: "short" } : { dateStyle: "medium", timeStyle: "short" });
}

function Item({ item, fresh, onDraft }) {
  const { channel, kind, sender, title, preview, link, at } = item;
  return (
    <li className={fresh ? "fresh" : ""}>
      <div className="arrival-head">
        <strong>{sender || CHANNELS[channel]}</strong>
        <small>{CHANNELS[channel]} · {when(at)}</small>
      </div>
      <p className="arrival-title">{title}</p>
      {preview && <p className="arrival-preview">{preview}</p>}
      {kind !== "gap" && (
        <div className="arrival-do">
          {/^https:\/\//.test(link) && <a href={link} target="_blank" rel="noreferrer">Open in {CHANNELS[channel]}</a>}
          <Button className="link brand" onClick={onDraft}><ReplyIcon /> Draft a reply</Button>
        </div>
      )}
    </li>
  );
}

// The bell, and under it what has come in. Opening the list marks it as seen.
export default function Bell({ arrivals, go, onDraft }) {
  const { data, items, unseen, markSeen } = arrivals;
  const [open, setOpen] = useState(false);
  const [asked, setAsked] = useState(!("Notification" in window) || Notification.permission !== "default");
  const fresh = useRef(new Set()); // those that were new when the list was opened
  const box = useRef(null);

  useEffect(() => {
    if (!open) {
      fresh.current = new Set();
      return;
    }
    const ids = items.filter((i) => !i.seen).map((i) => i.id);
    ids.forEach((id) => fresh.current.add(id));
    if (ids.length) markSeen(ids);
  }, [open, items, markSeen]);

  // Closes on Escape and on a click anywhere else.
  useEffect(() => {
    if (!open) return undefined;
    const outside = (e) => !box.current.contains(e.target) && setOpen(false);
    const escape = (e) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      box.current.querySelector("button").focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  if (!data?.configured) return null;
  const channels = Object.entries(data.channels);
  const on = channels.filter(([, c]) => c.on);
  const problems = on.filter(([, c]) => c.problem);
  const label = unseen ? `New messages: ${unseen}` : "New messages: none";
  return (
    <div className="bell" ref={box}>
      <button className="icon-button" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={label}
        title={label}>
        <BellIcon />
        {unseen > 0 && <span className="count" aria-hidden="true">{unseen > 99 ? "99+" : unseen}</span>}
      </button>
      {open && (
        <section className="arrivals" aria-label="New messages">
          <h2>New messages</h2>
          {!asked && (
            <p className="notice">
              Get a message on this computer too.{" "}
              <Button onClick={() => Notification.requestPermission().then(() => setAsked(true))}>Turn on</Button>
            </p>
          )}
          {problems.map(([name, c]) => (
            <p key={name} className="notice error">{CHANNELS[name]}: {c.problem}</p>
          ))}
          {items.length > 0 ? (
            <ul>
              {items.map((item) => (
                <Item key={item.id} item={item} fresh={fresh.current.has(item.id)}
                  onDraft={() => {
                    setOpen(false);
                    onDraft(item);
                  }} />
              ))}
            </ul>
          ) : (
            <p className="muted">
              {on.length > 0 ? (
                `Nothing new yet. Messages to you from ${on.map(([name]) => CHANNELS[name]).join(" and ")} show up here.`
              ) : (
                <>
                  You are not told about new messages yet.{" "}
                  <PageLink to="connections" go={(to) => { setOpen(false); go(to); }}>See Connections</PageLink>
                </>
              )}
            </p>
          )}
        </section>
      )}
    </div>
  );
}
