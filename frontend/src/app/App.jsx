import Chat from "../features/chat/Chat.jsx";
import Connections from "../features/connections/Connections.jsx";
import "./app.css";

export default function App() {
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="logo">TL</span>
          <div>
            <h1>TL Agent</h1>
            <p>Your work assistant</p>
          </div>
        </div>
        <Connections />
        <p className="footnote">Read-only. Answers can be wrong, so check the sources.</p>
      </aside>
      <Chat />
    </div>
  );
}
