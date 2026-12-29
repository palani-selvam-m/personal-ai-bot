import { useState } from "react";

// The user's ERP picture. Shows `children` while there is none.
export default function Avatar({ name, children }) {
  const [failed, setFailed] = useState("");
  if (!name || failed === name) return children;
  return (
    <img className="photo" alt="" onError={() => setFailed(name)}
      src={`/api/connections/erp/photo?user=${encodeURIComponent(name)}`} />
  );
}
