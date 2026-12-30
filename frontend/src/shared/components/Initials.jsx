import Avatar from "./Avatar.jsx";

export function initialsOf(name) {
  return (name || "?").trim().split(/\s+/).slice(0, 2).map((word) => word[0]).join("").toUpperCase();
}

// `look`: "brand", "soft", "dark" or nothing. `photo`: whether the user's own ERP picture
// is this person's. `src`: where someone else's is.
export default function Initials({ name, look = "", photo = false, src }) {
  const letters = <span>{initialsOf(name)}</span>;
  return (
    <span className={`initials ${look}`} aria-hidden="true">
      {photo || src ? <Avatar name={name} src={src}>{letters}</Avatar> : letters}
    </span>
  );
}
