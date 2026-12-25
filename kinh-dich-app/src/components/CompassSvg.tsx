import type { BatTrachDirection } from "../engine/batTrach.ts";

interface Props {
  cungPhi: string;
  directions: BatTrachDirection[];
  facingDeg: number;
}

const DIR_ANGLES: Record<string, number> = {
  "Bắc": 0,
  "Đông Bắc": 45,
  "Đông": 90,
  "Đông Nam": 135,
  "Nam": 180,
  "Tây Nam": 225,
  "Tây": 270,
  "Tây Bắc": 315,
};

export function CompassSvg({ cungPhi, directions, facingDeg }: Props) {
  return (
    <div style={{ display: "flex", justifyContent: "center", padding: "8px 0" }}>
      <svg viewBox="0 0 260 260" style={{ width: "100%", maxWidth: 270 }}>
        <circle cx="130" cy="130" r="118" fill="none" stroke="var(--border)" strokeWidth="1.5" />
        <circle cx="130" cy="130" r="78" fill="none" stroke="var(--border)" strokeDasharray="3 3" strokeWidth="1" />
        <circle cx="130" cy="130" r="34" fill="var(--gold-soft)" stroke="var(--gold)" strokeWidth="1.5" />
        <text x="130" y="126" textAnchor="middle" fill="var(--gold)" fontSize="11" fontWeight="700">
          {cungPhi}
        </text>
        <text x="130" y="140" textAnchor="middle" fill="var(--muted)" fontSize="8">
          {Math.round(facingDeg)}°
        </text>

        {directions.map((d) => {
          const deg = DIR_ANGLES[d.direction] ?? 0;
          const rad = ((deg - 90) * Math.PI) / 180;
          const x = 130 + Math.cos(rad) * 96;
          const y = 130 + Math.sin(rad) * 96;
          const isCat = d.type === "Cát";
          return (
            <g key={d.direction}>
              <line
                x1={130 + Math.cos(rad) * 36}
                y1={130 + Math.sin(rad) * 36}
                x2={130 + Math.cos(rad) * 76}
                y2={130 + Math.sin(rad) * 76}
                stroke={isCat ? "var(--cat)" : "var(--hung)"}
                strokeWidth="1.4"
                opacity="0.6"
              />
              <circle
                cx={x}
                cy={y}
                r="22"
                fill={isCat ? "rgba(34, 197, 94, 0.14)" : "rgba(239, 68, 68, 0.12)"}
                stroke={isCat ? "var(--cat)" : "var(--hung)"}
                strokeWidth="1.2"
              />
              <text x={x} y={y - 3} textAnchor="middle" fill="var(--text)" fontSize="8" fontWeight="700">
                {d.direction}
              </text>
              <text x={x} y={y + 8} textAnchor="middle" fill={isCat ? "var(--cat)" : "var(--hung)"} fontSize="7" fontWeight="600">
                {d.star}
              </text>
            </g>
          );
        })}

        {/* Facing direction pointer */}
        {(() => {
          const rad = ((facingDeg - 90) * Math.PI) / 180;
          const px = 130 + Math.cos(rad) * 68;
          const py = 130 + Math.sin(rad) * 68;
          return <line x1="130" y1="130" x2={px} y2={py} stroke="var(--accent)" strokeWidth="2.5" strokeLinecap="round" />;
        })()}
      </svg>
    </div>
  );
}
