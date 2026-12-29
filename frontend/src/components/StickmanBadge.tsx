/** Minimal inline SVG brand mark matching the official hand-drawn stickman mascot. */
export function StickmanBadge({ size = 34 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 100 100" fill="none" aria-hidden="true">
      <circle cx="50" cy="40" r="22" fill="#fffdf5" stroke="#1e2022" strokeWidth="5" />
      <path
        d="M30 34 C26 22, 36 14, 48 16 C56 10, 70 14, 72 28 C64 24, 52 24, 42 28 C38 30, 34 32, 30 34 Z"
        fill="#1a535c"
        stroke="#1e2022"
        strokeWidth="4"
        strokeLinejoin="round"
      />
      <ellipse cx="43" cy="41" rx="2.5" ry="4" fill="#1e2022" />
      <ellipse cx="57" cy="41" rx="2.5" ry="4" fill="#1e2022" />
      <path d="M42 50 C46 56, 54 56, 58 50" stroke="#1e2022" strokeWidth="3.5" strokeLinecap="round" />
      <line x1="50" y1="62" x2="50" y2="86" stroke="#1e2022" strokeWidth="5" strokeLinecap="round" />
      <line x1="50" y1="68" x2="32" y2="80" stroke="#1e2022" strokeWidth="4.5" strokeLinecap="round" />
      <line x1="50" y1="68" x2="72" y2="56" stroke="#f59e0b" strokeWidth="4.5" strokeLinecap="round" />
      <circle cx="75" cy="54" r="4" fill="#fffdf5" stroke="#1e2022" strokeWidth="3" />
    </svg>
  );
}
