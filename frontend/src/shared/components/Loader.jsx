import { RobotFace } from "./Robot.jsx";
import "./loader.css";

// Shown while something is read. `cards`: how many cards of the page to hint at below the bar.
export default function Loader({ label, cards = 0 }) {
  return (
    <>
      <div className="loader" role="status">
        <span>{label}…</span>
        <span className="loader-bar" aria-hidden="true" />
      </div>
      {Array.from({ length: cards }, (_, i) => (
        <div key={i} className="card loader-card" aria-hidden="true"><span /><span /><span /></div>
      ))}
    </>
  );
}

// Before anything else can be shown.
export function PageLoader({ label }) {
  return (
    <div className="page-loader">
      <RobotFace alive />
      <Loader label={label} />
    </div>
  );
}
