import { pieces } from "./mentions.js";

// A text in which the people mentioned with @ stand out.
export default function Mentioned({ text, names }) {
  return pieces(text, names).map((piece, i) =>
    piece.mention ? <span key={i} className="mention">{piece.text}</span> : piece.text,
  );
}
