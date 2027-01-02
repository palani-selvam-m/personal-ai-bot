import { SidebarIcon } from "../shared/components/Icons.jsx";

export default function SidebarButton({ open, onToggle }) {
  const label = open ? "Hide sidebar" : "Show sidebar";
  return (
    <button className="icon-button plain sidebar-button" onClick={onToggle} aria-label={label} title={label}
      aria-expanded={open} aria-controls="rail">
      <SidebarIcon />
    </button>
  );
}
