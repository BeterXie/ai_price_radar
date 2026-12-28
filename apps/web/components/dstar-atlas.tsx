/** Decorative orbital artwork shared by DStar's wide and compact placements. */
export function DStarAtlas({ className = "" }: { className?: string }) {
  return <svg className={`dstar-atlas ${className}`.trim()} viewBox="0 0 320 200" fill="none" aria-hidden="true" focusable="false">
    <g stroke="currentColor">
      <circle cx="186" cy="100" r="91" opacity=".18" />
      <circle cx="186" cy="100" r="73" opacity=".26" strokeDasharray="1 7" />
      <g transform="rotate(-23 186 100)" opacity=".6">
        <ellipse cx="186" cy="100" rx="100" ry="27" />
        <ellipse cx="186" cy="100" rx="73" ry="19" />
        <ellipse cx="186" cy="100" rx="46" ry="12" />
      </g>
      <path d="m114 28 144 144M93 137l186-74" opacity=".2" />
    </g>
    <g fill="currentColor" opacity=".6">
      <circle cx="85" cy="31" r="1.3" /><circle cx="299" cy="45" r="1.5" />
      <circle cx="285" cy="164" r="1.6" /><circle cx="56" cy="137" r="1" />
      <circle cx="148" cy="178" r="1" /><circle cx="231" cy="18" r="1.2" />
    </g>
    <g className="relay-motif-detail">
      <circle cx="101" cy="131" r="5" fill="#79f4bd" />
      <circle cx="248" cy="65" r="6" fill="#39d9e7" />
      <circle cx="211" cy="123" r="4" fill="#7b96ff" />
      <path d="M186 63q4 33 37 37-33 4-37 37-4-33-37-37 33-4 37-37Z" fill="#eaf1ff" />
      <circle cx="186" cy="100" r="7" fill="#e3ff64" />
    </g>
  </svg>;
}
