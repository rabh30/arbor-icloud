const PATHS = {
  dash: "M4 13h7V4H4zm9 7h7v-9h-7zM4 20h7v-5H4zm9-11h7V4h-7z",
  stack: "M4 7h16v12H4zM7 4h10",
  set: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm7.4-3a7.4 7.4 0 0 0-.1-1.2l2-1.6-2-3.4-2.4 1a7.5 7.5 0 0 0-2-1.2L14.5 3h-5l-.4 2.6a7.5 7.5 0 0 0-2 1.2l-2.4-1-2 3.4 2 1.6a7.4 7.4 0 0 0 0 2.4l-2 1.6 2 3.4 2.4-1a7.5 7.5 0 0 0 2 1.2l.4 2.6h5l.4-2.6a7.5 7.5 0 0 0 2-1.2l2.4 1 2-3.4-2-1.6c.1-.4.1-.8.1-1.2z",
  side: "M4 5h16v14H4zM9 5v14",
  folder: "M3 7h6l2 2h10v10H3z",
  chev: "M9 6l6 6-6 6",
  ext: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  dl: "M12 4v11M7 10l5 5 5-5M5 19h14",
  drive: "M3 13h18v6H3zM5 13l2-8h10l2 8M17 16h.01",
  check: "M5 12l4 4 10-10",
  key: "M8 19a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM11 12l8-8M16 7l3 3M14 9l2 2",
  lock: "M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM9 12l2 2 4-4",
  layers: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5",
  x: "M6 6l12 12M18 6 6 18",
  phone: "M7 2h10v20H7zM11 18h2",
  face: "M4 8V6a2 2 0 0 1 2-2h2M16 4h2a2 2 0 0 1 2 2v2M20 16v2a2 2 0 0 1-2 2h-2M8 20H6a2 2 0 0 1-2-2v-2M9 9v1.5M15 9v1.5M12 9v4h-1M9.5 16a3.5 3.5 0 0 0 5 0",
  win: "M4 4h16v16H4zM4 9h16",
} as const;

export type IconName = keyof typeof PATHS;

/** The cloud-to-drive picture from the sign-in pop-up: photo tiles fly from iCloud to a drive. */
export function CloudToDrive({ small = false }: { small?: boolean }) {
  return (
    <div className={small ? "art small" : "art"} aria-hidden="true">
      <svg className="art-cloud" viewBox="0 0 64 64" fill="none">
        <path d="M18 46a12 12 0 1 1 3-23.6A15 15 0 0 1 49 26a10 10 0 0 1-2 20z" fill="#12343b" stroke="#5fd4e6" strokeWidth="2.5" />
      </svg>
      <svg className="art-drive" viewBox="0 0 64 64" fill="none">
        <rect x="8" y="30" width="48" height="18" rx="5" fill="#12343b" stroke="#5fd4e6" strokeWidth="2.5" />
        <path d="M14 30l6-16h24l6 16" stroke="#5fd4e6" strokeWidth="2.5" />
        <circle cx="46" cy="39" r="2.5" fill="#5fd4e6" />
      </svg>
      {["#e8a35a", "#6cc3a0", "#b48ee6", "#5fa8e6"].map((c, i) => (
        <i key={c} className="tile" style={{ background: c, animationDelay: `${i * 0.8}s` }} />
      ))}
    </div>
  );
}

export function Icon({ name }: { name: keyof typeof PATHS }) {
  return (
    <svg className="ic" viewBox="0 0 24 24" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}

/** The app icon ("Photo vault", dark version: the app's own look is dark). Source: src-tauri/icons/source. */
export function Mark() {
  return (
    <svg className="mark" viewBox="0 0 256 256" aria-hidden="true">
      <defs>
        <linearGradient id="mk-tile" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#25363f" /><stop offset="1" stopColor="#0a0f13" /></linearGradient>
        <linearGradient id="mk-lid" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#6fdeec" /><stop offset="1" stopColor="#4cc9dc" /></linearGradient>
        <linearGradient id="mk-box" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#34b7cd" /><stop offset="1" stopColor="#2398ad" /></linearGradient>
      </defs>
      <rect x="8" y="8" width="240" height="240" rx="52" fill="url(#mk-tile)" />
      <rect x="9.5" y="9.5" width="237" height="237" rx="50.5" fill="none" stroke="#5fd6e6" strokeOpacity=".32" strokeWidth="3" />
      <g transform="rotate(-10 109 81)">
        <rect x="70" y="42" width="78" height="78" rx="7.8" fill="#fff" />
        <rect x="77.02" y="49.02" width="63.96" height="63.96" rx="3.12" fill="#cfeef4" />
        <path d="M77.02 112.98 L99.64 81 L115.24 99.72 L124.6 90.36 L140.98 112.98Z" fill="#30b0c7" />
        <circle cx="126.16" cy="65.4" r="6.24" fill="#f0b443" />
      </g>
      <g transform="rotate(9 151 75)">
        <rect x="112" y="36" width="78" height="78" rx="7.8" fill="#fff" />
        <rect x="119.02" y="43.02" width="63.96" height="63.96" rx="3.12" fill="#dff3f7" />
        <path d="M119.02 106.98 L141.64 75 L157.24 93.72 L166.6 84.36 L182.98 106.98Z" fill="#1f8fa3" />
        <circle cx="168.16" cy="59.4" r="6.24" fill="#f0b443" />
      </g>
      <rect x="56" y="126" width="144" height="92" rx="14" fill="url(#mk-box)" />
      <rect x="46" y="110" width="164" height="30" rx="11" fill="url(#mk-lid)" />
      <rect x="106" y="158" width="44" height="12" rx="6" fill="#04222a" fillOpacity=".45" />
    </svg>
  );
}
