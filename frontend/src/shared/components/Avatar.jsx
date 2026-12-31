import { useState } from "react";

// An ERP picture: of `src`, or else the user's own. Shows `children` while there is none.
export default function Avatar({ name, src, children }) {
  const [failed, setFailed] = useState("");
  if (!name || failed === name) return children;
  return (
    <img className="photo" alt="" loading="lazy" draggable={false} onError={() => setFailed(name)}
      src={src || `/api/connections/erp/photo?user=${encodeURIComponent(name)}`} />
  );
}
