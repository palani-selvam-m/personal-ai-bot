import { useId, useState } from "react";
import { ErpLogo } from "./Icons.jsx";
import "./robot.css";

const Shades = ({ id, ...line }) => (
  <linearGradient id={id} gradientUnits="userSpaceOnUse" {...line}>
    <stop offset="0%" stopColor="#ff7847" />
    <stop offset="52%" stopColor="#f23f29" />
    <stop offset="100%" stopColor="#dc1e44" />
  </linearGradient>
);

// The assistant's face, wherever a small logo is needed. `alive`: it blinks.
export function RobotFace({ alive = false }) {
  const shell = useId();
  return (
    <svg viewBox="0 0 64 64" fill="none" aria-hidden="true">
      <defs>
        <Shades id={shell} x1="10" y1="6" x2="54" y2="58" />
      </defs>
      <path d="M32 5 54 17.5v29L32 59 10 46.5v-29L32 5Z" fill={`url(#${shell})`} />
      <path d="M32 5 54 17.5l-22 12-22-12L32 5Z" fill="#ff8a5b" fillOpacity="0.35" />
      <rect x="16" y="25" width="32" height="19" rx="7" fill="#121011" stroke="#ff9e7d" strokeOpacity="0.45" strokeWidth="1.5" />
      <g className={alive ? "robot-eyes" : undefined}>
        <circle cx="25" cy="33.5" r="2.7" fill="#ff7a45" />
        <circle cx="25.8" cy="32.7" r="0.9" fill="#fff" />
        <circle cx="39" cy="33.5" r="2.7" fill="#ff7a45" />
        <circle cx="39.8" cy="32.7" r="0.9" fill="#fff" />
        <path d="M29 38.2c1.5 1.5 4.5 1.5 6 0" stroke="#ff9e7d" strokeWidth="1.8" strokeLinecap="round" />
      </g>
    </svg>
  );
}

// The whole robot, with the ERP logo on its chest. It waves each time `waves` goes up.
export function RobotDrawing({ waves }) {
  const [calm, setCalm] = useState(0); // the last wave that is over
  const shell = useId();
  const body = useId();
  return (
    <svg viewBox="0 0 140 148" fill="none" aria-hidden="true">
      <defs>
        <Shades id={shell} x1="30" y1="14" x2="110" y2="125" />
        <linearGradient id={body} x1="48" y1="74" x2="92" y2="122" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#2a2d3a" />
          <stop offset="100%" stopColor="#171922" />
        </linearGradient>
      </defs>
      <ellipse className="robot-shadow" cx="70" cy="138" rx="28" ry="5.5" />
      <g className="robot-float">
        <g className="robot-left-arm">
          <rect x="31" y="82" width="12" height="24" rx="6" fill={`url(#${shell})`} />
          <circle cx="37" cy="107" r="4.5" fill="#ff9e7d" />
        </g>
        {/* A new key starts the wave afresh, also in the middle of one. */}
        <g key={waves} className={`robot-right-arm${waves > calm ? " fast" : ""}`} onAnimationEnd={() => setCalm(waves)}>
          <rect x="97" y="64" width="12" height="25" rx="6" fill={`url(#${shell})`} />
          <circle cx="103" cy="61" r="6" fill="#ff9e7d" />
          <path d="M113 52c4 3 5 8 3 12" stroke="#ff8a5b" strokeWidth="2" strokeLinecap="round" opacity="0.8" />
          <path d="M118 48c5 5 6 12 3 18" stroke="#ff8a5b" strokeWidth="1.6" strokeLinecap="round" opacity="0.45" />
        </g>
        <rect className="robot-body" x="47" y="72" width="46" height="45" rx="12" fill={`url(#${body})`} strokeWidth="2" />
        <ErpLogo x="58.5" y="81" width="23" height="26.6" />
        <path d="M56 118h28l-4 6H60l-4-6Z" fill={`url(#${shell})`} />
        <ellipse cx="70" cy="126" rx="10" ry="2.5" fill="#ff8a5b" opacity="0.85" />
        <rect x="62" y="66" width="16" height="7" rx="3.5" fill="#3b3f52" />
        <path d="M70 14V6" stroke="#ff7847" strokeWidth="2.5" strokeLinecap="round" />
        <circle cx="70" cy="5" r="3.8" fill="#ff8a5b" />
        <path d="m70 13 32 18v29L70 77 38 60V31l32-18Z" fill={`url(#${shell})`} />
        <path d="m70 13 32 18-32 16-32-16 32-18Z" fill="#ffa07a" fillOpacity="0.32" />
        <rect x="32" y="40" width="6" height="16" rx="3" fill="#2a2d3a" stroke="#ff8a5b" strokeWidth="1.2" />
        <rect x="102" y="40" width="6" height="16" rx="3" fill="#2a2d3a" stroke="#ff8a5b" strokeWidth="1.2" />
        <rect x="46" y="36" width="48" height="27" rx="10" fill="#111218" stroke="#ff9e7d" strokeOpacity="0.5" strokeWidth="1.6" />
        <g className="robot-eyes">
          <circle cx="59" cy="48" r="4" fill="#ff7847" />
          <circle cx="60.3" cy="46.6" r="1.4" fill="#fff" />
          <circle cx="81" cy="48" r="4" fill="#ff7847" />
          <circle cx="82.3" cy="46.6" r="1.4" fill="#fff" />
          <ellipse cx="53.5" cy="53.5" rx="2.8" ry="1.4" fill="#ff6b35" opacity="0.45" />
          <ellipse cx="86.5" cy="53.5" rx="2.8" ry="1.4" fill="#ff6b35" opacity="0.45" />
          <path d="M65.5 54.5c2.3 2.7 6.7 2.7 9 0" stroke="#ff9e7d" strokeWidth="2.2" strokeLinecap="round" />
        </g>
      </g>
    </svg>
  );
}

// A click makes it wave and say the next thing.
export default function Robot({ says }) {
  const [clicks, setClicks] = useState(0);
  return (
    <button type="button" className="robot" onClick={() => setClicks(clicks + 1)} title="Say hi">
      <span className="robot-says">
        <i /> {says[clicks % says.length]}
      </span>
      <RobotDrawing waves={clicks} />
    </button>
  );
}
