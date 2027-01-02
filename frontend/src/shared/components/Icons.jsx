import { useId } from "react";

// Kept inline so nothing loads from outside. The Gmail and Teams logos are
// simplified drawings.

export function GmailLogo() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path fill="#4285f4" d="M2 8.2 6 11.2V20H3.5A1.5 1.5 0 0 1 2 18.5Z" />
      <path fill="#34a853" d="M22 8.2 18 11.2V20h2.5a1.5 1.5 0 0 0 1.5-1.5Z" />
      <path fill="#ea4335" d="M6 11.2V6.5l6 4.5 6-4.5v4.7l-6 4.5Z" />
      <path fill="#c5221f" d="M2 6.5v1.7l4 3V6.5L4.6 5.45C3.55 4.65 2 5.4 2 6.5Z" />
      <path fill="#fbbc04" d="M22 6.5v1.7l-4 3V6.5l1.4-1.05c1.05-.8 2.6-.05 2.6 1.05Z" />
    </svg>
  );
}

export function OutlookLogo() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <rect x="8" y="3.5" width="14" height="17" rx="1.5" fill="#28a8ea" />
      <path fill="#0a5ca8" d="M8 11.5 15 16l7-4.5V19a1.5 1.5 0 0 1-1.5 1.500h-11A1.5 1.5 0 0 1 8 19Z" />
      <rect x="2" y="6.5" width="12" height="11" rx="1.5" fill="#0f78d4" />
      <ellipse cx="8" cy="12" rx="2.600" ry="3" fill="none" stroke="#fff" strokeWidth="1.700" />
    </svg>
  );
}

export function TeamsLogo() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="18.5" cy="7" r="2.3" fill="#7b83eb" />
      <path fill="#7b83eb" d="M15 10.5h7v5a3.5 3.5 0 0 1-7 0Z" />
      <circle cx="11.5" cy="5.5" r="3.2" fill="#5059c9" />
      <path fill="#7b83eb" d="M7 10h10v6a5 5 0 0 1-10 0Z" />
      <rect x="2" y="7.5" width="11" height="11" rx="1.5" fill="#4b53bc" />
      <path fill="#fff" d="M4.8 10.3h5.4v1.6H8.4v4.8H6.6v-4.8H4.8Z" />
    </svg>
  );
}

export function ErpLogo(place) {
  // The logo appears more than once, so each copy needs its own gradient id.
  const gradient = useId();
  return (
    <svg viewBox="0 0 268 310" aria-hidden="true" {...place}>
      <path
        fill={`url(#${gradient})`}
        d="M250.244 67.2222L133.723 134.444L53.8219 87.7778L133.723 41.1111L178.667 67.2222L214.178 46.6667L133.723 0L0 77.2222V97.7778L115.967 165.556V258.333L35.5114 211.667V160L0 139.444V232.222L133.723 310L152.033 299.444V165.556L231.934 118.889V211.667L187.545 237.778V278.889L268 232.222V77.2222L250.244 67.2222Z"
      />
      <defs>
        <linearGradient
          id={gradient}
          x1="133.984"
          y1="57.6222"
          x2="133.984"
          y2="271.758"
          gradientUnits="userSpaceOnUse"
        >
          <stop stopColor="#ff6c3a" />
          <stop offset="1" stopColor="#ff0042" />
        </linearGradient>
      </defs>
    </svg>
  );
}

function Line({ children }) {
  return (
    <svg className="line-icon" viewBox="0 0 24 24" aria-hidden="true">
      {children}
    </svg>
  );
}

export const SidebarIcon = () => (
  <Line>
    <rect x="3" y="4" width="18" height="16" rx="3" />
    <path d="M9.5 4v16" />
  </Line>
);

export const MicIcon = () => (
  <Line>
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
  </Line>
);

export const StopIcon = () => (
  <Line>
    <rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" />
  </Line>
);

export const CopyIcon = () => (
  <Line>
    <rect x="9" y="9" width="11" height="11" rx="2" />
    <path d="M5 15V6a2 2 0 0 1 2-2h8" />
  </Line>
);

export const CheckIcon = () => (
  <Line>
    <path d="m5 12.5 4.5 4.5L19 7.5" />
  </Line>
);

export const RetryIcon = () => (
  <Line>
    <path d="M20 12a8 8 0 1 1-2.6-5.9M20 4v5h-5" />
  </Line>
);

export const EditIcon = () => (
  <Line>
    <path d="M4 20h4L19 9l-4-4L4 16ZM13.5 6.5l4 4" />
  </Line>
);

export const ChevronIcon = () => (
  <Line>
    <path d="m7 10 5 5 5-5" />
  </Line>
);

export const PlusIcon = () => (
  <Line>
    <path d="M12 5v14M5 12h14" />
  </Line>
);

export const ThumbUpIcon = () => (
  <Line>
    <path d="M7 11v9H4v-9ZM7 11l4-8a2.5 2.5 0 0 1 2.5 2.5V9H19a2 2 0 0 1 2 2.3l-1.2 7A2 2 0 0 1 17.8 20H7" />
  </Line>
);

export const ThumbDownIcon = () => (
  <Line>
    <path d="M7 13V4H4v9ZM7 13l4 8a2.5 2.5 0 0 0 2.5-2.5V15H19a2 2 0 0 0 2-2.3l-1.2-7A2 2 0 0 0 17.8 4H7" />
  </Line>
);

export const SearchIcon = () => (
  <Line>
    <circle cx="11" cy="11" r="6.5" />
    <path d="m20 20-4.2-4.2" />
  </Line>
);

export const SendIcon = () => (
  <Line>
    <path d="M21 3 10.5 13.5M21 3l-6.5 18-4-7.5L3 9.5Z" />
  </Line>
);

export const PlugIcon = () => (
  <Line>
    <path d="M9 3v5M15 3v5M7 8h10v3a5 5 0 0 1-10 0ZM12 16v5" />
  </Line>
);

export const UnplugIcon = () => (
  <Line>
    <path d="m4 4 16 16M9 3v2M15 3v5M8 8H7v3a5 5 0 0 0 7.600 4.300M12.500 8H17v3c0 .7-.1 1.300-.400 1.900M12 16v5" />
  </Line>
);

export const LogOutIcon = () => (
  <Line>
    <path d="M10 4H5v16h5M15 8l4 4-4 4M19 12H9" />
  </Line>
);

export const GearIcon = () => (
  <Line>
    <circle cx="12" cy="12" r="3" />
    <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M18.7 5.3l-2.1 2.1M7.4 16.6l-2.1 2.1" />
  </Line>
);

export const TrashIcon = () => (
  <Line>
    <path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13" />
  </Line>
);

export const ClockIcon = () => (
  <Line>
    <circle cx="12" cy="12" r="8.500" />
    <path d="M12 7v5l3.500 2" />
  </Line>
);

export const ShieldIcon = () => (
  <Line>
    <path d="M12 3 4.5 6v5c0 5 3.2 8.5 7.5 10 4.3-1.5 7.5-5 7.5-10V6Z" />
    <path d="m9 12 2 2 4-4" />
  </Line>
);

export const AlertIcon = () => (
  <Line>
    <path d="M12 4 2.5 20h19ZM12 10v4M12 17v.5" />
  </Line>
);

export const RecordsIcon = () => (
  <Line>
    <path d="M6 3h8l4 4v14H6ZM14 3v4h4M9 12h6M9 16h6" />
  </Line>
);

export const MailIcon = () => (
  <Line>
    <rect x="3" y="5" width="18" height="14" rx="3" />
    <path d="m4 7 8 6 8-6" />
  </Line>
);

export const BellIcon = () => (
  <Line>
    <path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15ZM10 21h4" />
  </Line>
);

export const BellOffIcon = () => (
  <Line>
    <path d="M8.2 6.4A6 6 0 0 1 18 11v4M6 10v6l-1.5 2H17M10 21h4M4 4l16 16" />
  </Line>
);

export const ReplyIcon = () => (
  <Line>
    <path d="M9 7 4 12l5 5M4 12h10a6 6 0 0 1 6 6" />
  </Line>
);

export const ChartIcon = () => (
  <Line>
    <path d="M4 20V4M4 20h16M8 16v-4M12.5 16V8M17 16v-6" />
  </Line>
);

export const ChatIcon = () => (
  <Line>
    <path d="M4 5h16v11H9l-5 4Z" />
  </Line>
);

export const TeamIcon = () => (
  <Line>
    <circle cx="9" cy="8" r="3.5" />
    <path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 5a3.5 3.5 0 0 1 0 6.5M17.5 14a6.5 6.5 0 0 1 4 6" />
  </Line>
);

// A brain: what the assistant remembers.
export const MemoryIcon = () => (
  <Line>
    <path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z" />
    <path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z" />
    <path d="M15 13a4.500 4.500 0 0 1-3-4 4.500 4.500 0 0 1-3 4" />
  </Line>
);

export const CloseIcon = () => (
  <Line>
    <path d="M6 6l12 12M18 6 6 18" />
  </Line>
);

export const ClipboardIcon = () => (
  <Line>
    <rect x="5" y="4.500" width="14" height="16.500" rx="2.500" />
    <path d="M9 4.500V3h6v3H9ZM9 13.500l2 2 4-4" />
  </Line>
);

export const LinkIcon = () => (
  <Line>
    <path d="M10 14a4 4 0 0 0 5.700 0l3.600-3.600a4 4 0 0 0-5.700-5.700L12.400 6M14 10a4 4 0 0 0-5.700 0l-3.600 3.600a4 4 0 0 0 5.700 5.700l1.200-1.300" />
  </Line>
);

export const ChartTreeIcon = () => (
  <Line>
    <circle cx="12" cy="6" r="2.800" />
    <path d="M12 9v4M5.500 16.500V13h13v3.500" />
    <circle cx="5.500" cy="18.500" r="2" />
    <circle cx="18.500" cy="18.500" r="2" />
  </Line>
);

export const UpDownIcon = () => (
  <Line>
    <path d="m8 9.500 4-4 4 4M8 14.500l4 4 4-4" />
  </Line>
);

export const LockIcon = () => (
  <Line>
    <rect x="5" y="11" width="14" height="9.500" rx="2.500" />
    <path d="M8 11V8a4 4 0 0 1 8 0v3" />
  </Line>
);

export const ExpandIcon = () => (
  <Line>
    <path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7" />
  </Line>
);

export const ShrinkIcon = () => (
  <Line>
    <path d="M20 10h-6V4M14 10l6-6M4 14h6v6M10 14l-6 6" />
  </Line>
);

export const ActivityIcon = () => (
  <Line>
    <path d="M3 12h4l3-8 4 16 3-8h4" />
  </Line>
);

export const MinusIcon = () => (
  <Line>
    <path d="M6 12h12" />
  </Line>
);

export const SquareIcon = () => (
  <Line>
    <rect x="6" y="6" width="12" height="12" rx="2" />
  </Line>
);

export const SunIcon = () => (
  <Line>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8" />
  </Line>
);

export const MoonIcon = () => (
  <Line>
    <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />
  </Line>
);

export const EyeIcon = () => (
  <Line>
    <path d="M2.5 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12Z" />
    <circle cx="12" cy="12" r="2.800" />
  </Line>
);

export const TaskIcon = () => (
  <Line>
    <rect x="4" y="4" width="16" height="16" rx="3.500" />
    <path d="m8.500 12.200 2.500 2.500 4.800-5.200" />
  </Line>
);

export const BotIcon = () => (
  <Line>
    <rect x="4" y="8.500" width="16" height="11" rx="3.500" />
    <path d="M12 8.500v-4M9 13v2M15 13v2" />
  </Line>
);

export const BackIcon = () => (
  <Line>
    <path d="m14.500 5-7 7 7 7" />
  </Line>
);

export const BulbIcon = () => (
  <Line>
    <path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.8 10.6c.5.5.8 1.1.8 1.9h6c0-.8.3-1.4.8-1.9A6 6 0 0 0 12 3Z" />
  </Line>
);

export const StepsIcon = () => (
  <Line>
    <path d="M10 6h10M10 12h10M10 18h10M4.5 6h.5M4.5 12h.5M4.5 18h.5" />
  </Line>
);
