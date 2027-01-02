import { CheckIcon } from "../../shared/components/Icons.jsx";
import "./goal.css";

const MARK = /\[RESOLVED by ([^\]\n]*)\]\s?([\s\S]*?)\s?\[\/RESOLVED\]/g;

// The question as it was asked, with what somebody's agent has answered already ticked off.
export default function Goal({ text, wanted }) {
  const parts = (wanted || "").split(MARK); // text, who, answered part, text, who, ...
  if (parts.length === 1) return text;
  return parts.map((part, i) => {
    if (i % 3 === 0) return part;
    if (i % 3 === 1) return null;
    return (
      <span key={i} className="resolved" title={`Answered by ${parts[i - 1]}`}>
        <CheckIcon /><span className="sr-only">Answered already: </span>{part}
      </span>
    );
  });
}

// Whose agents answered a part of it, each once.
export const answeredBy = (wanted) =>
  [...new Set([...(wanted || "").matchAll(MARK)].map((mark) => mark[1]))].join(" and ");
