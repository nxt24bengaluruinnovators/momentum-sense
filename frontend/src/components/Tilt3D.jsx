// src/components/Tilt3D.jsx
// The card and the confidence chip every view uses. The names are kept from the first design (a tilting card and a
// flame badge) so the views did not have to change; both are now flat.
import React from 'react';

export function Tilt3DCard({
  children,
  className = '',
  heatLevel = 'NONE', // BLAZING | WARM | NONE: how strongly the border is accented
  onClick,
}) {
  const surface = heatLevel === 'BLAZING' ? 'fire-blazing' : heatLevel === 'WARM' ? 'fire-warm' : 'card-3d';
  const clickable = Boolean(onClick);
  return (
    <div
      onClick={onClick}
      onKeyDown={clickable ? (e) => (e.key === 'Enter' || e.key === ' ') && e.target === e.currentTarget && onClick(e) : undefined}
      role={clickable ? 'button' : undefined}
      tabIndex={clickable ? 0 : undefined}
      className={`relative rounded-2xl ${surface} ${clickable ? 'card-click' : ''} ${className}`}
    >
      {children}
    </div>
  );
}

const LEVEL_STYLE = {
  High: 'bg-[#10B981]/15 text-[#34D399] border-[#10B981]/40',
  Medium: 'bg-[#FBBF24]/15 text-[#FBBF24] border-[#FBBF24]/40',
  Low: 'bg-white/5 text-[#A7B4C6] border-white/15',
};

// The confidence score of an open offer, or the status of a settled one.
export function FireHeatBadge({ heat }) {
  const base = 'inline-flex items-center gap-1 text-[11px] font-bold px-2.5 py-0.5 rounded-full border whitespace-nowrap';
  if (!heat || heat.tier === 'COOLED') {
    return (
      <span
        className={`${base} ${
          heat?.status === 'approved'
            ? 'bg-[#10B981]/15 text-[#34D399] border-[#10B981]/40'
            : heat?.status === 'rejected'
            ? 'bg-[#FF1E42]/15 text-[#FF8A9B] border-[#FF1E42]/40'
            : 'bg-white/5 text-[#A7B4C6] border-white/15'
        }`}
      >
        {heat?.label || 'Closed'}
      </span>
    );
  }
  return (
    <span className={`${base} ${LEVEL_STYLE[heat.level] || LEVEL_STYLE.Low}`}>
      {heat.score === null ? 'Confidence not scored' : `Confidence ${heat.score} · ${heat.level}`}
    </span>
  );
}
