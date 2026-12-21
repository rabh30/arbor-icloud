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

export function Mark() {
  return (
    <svg className="mark" viewBox="0 0 1024 1024" aria-hidden="true">
      <defs>
        <linearGradient id="mk" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#5fd3e4" />
          <stop offset="1" stopColor="#1a8ea3" />
        </linearGradient>
      </defs>
      <rect x="32" y="32" width="960" height="960" rx="224" fill="url(#mk)" />
      <path d="M300 690h440a150 150 0 0 0 18-299 220 220 0 0 0-420-40 170 170 0 0 0-38 339z" fill="#fff" />
      <path d="M512 430v220M420 560l92 92 92-92" fill="none" stroke="#0b4f5b" strokeWidth="56" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
