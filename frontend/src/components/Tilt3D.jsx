// src/components/Tilt3D.jsx
import React, { useRef, useState } from 'react';
import { motion, useMotionValue, useSpring, useTransform } from 'framer-motion';
import { Flame } from 'lucide-react';

export function Tilt3DCard({
  children,
  className = '',
  heatLevel = 'NONE', // BLAZING | WARM | NONE
  onClick,
}) {
  const ref = useRef(null);
  const [glare, setGlare] = useState({ x: 50, y: 50, opacity: 0 });

  const x = useMotionValue(0);
  const y = useMotionValue(0);

  const rotateX = useSpring(useTransform(y, [-0.5, 0.5], [7, -7]), { stiffness: 280, damping: 24 });
  const rotateY = useSpring(useTransform(x, [-0.5, 0.5], [-7, 7]), { stiffness: 280, damping: 24 });

  const handleMouseMove = (e) => {
    if (!ref.current) return;
    const rect = ref.current.getBoundingClientRect();
    const px = (e.clientX - rect.left) / rect.width;
    const py = (e.clientY - rect.top) / rect.height;
    x.set(px - 0.5);
    y.set(py - 0.5);
    setGlare({ x: px * 100, y: py * 100, opacity: 1 });
  };

  const handleMouseLeave = () => {
    x.set(0);
    y.set(0);
    setGlare((g) => ({ ...g, opacity: 0 }));
  };

  const heatClass =
    heatLevel === 'BLAZING'
      ? 'fire-blazing'
      : heatLevel === 'WARM'
      ? 'fire-warm'
      : 'card-3d';

  return (
    <div className="perspective-1000">
      <motion.div
        ref={ref}
        style={{ rotateX, rotateY }}
        whileHover={{ y: -4, scale: 1.01 }}
        whileTap={{ scale: 0.99 }}
        onMouseMove={handleMouseMove}
        onMouseLeave={handleMouseLeave}
        onClick={onClick}
        className={`relative rounded-2xl transition-colors preserve-3d overflow-hidden ${heatClass} ${className}`}
      >
        {/* Dynamic 3D Specular Spotlight */}
        <div
          className="pointer-events-none absolute inset-0 transition-opacity duration-300"
          style={{
            opacity: glare.opacity,
            background: `radial-gradient(circle at ${glare.x}% ${glare.y}%, rgba(255, 145, 77, 0.16), transparent 60%)`,
          }}
        />
        <div className="relative z-10">{children}</div>
      </motion.div>
    </div>
  );
}

export function FireHeatBadge({ heat }) {
  if (!heat || heat.tier === 'COOLED') {
    return (
      <span
        className={`inline-flex items-center gap-1 text-[10px] font-bold px-2.5 py-0.5 rounded-full border ${
          heat?.status === 'approved'
            ? 'bg-[#10B981]/15 text-[#34D399] border-[#10B981]/40'
            : heat?.status === 'rejected'
            ? 'bg-[#FF1E42]/15 text-[#FF8A9B] border-[#FF1E42]/40'
            : 'bg-white/5 text-[#9C887B] border-white/10'
        }`}
      >
        {heat?.label || 'Closed'}
      </span>
    );
  }

  if (heat.tier === 'BLAZING') {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-black uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-gradient-to-r from-[#FF1E42] to-[#FF6B00] text-white shadow-[0_0_16px_rgba(255,56,30,0.75)]">
        <Flame className="w-3.5 h-3.5 fill-yellow-200 text-yellow-100 animate-flame" />
        Confidence {heat.score} • {heat.level}
      </span>
    );
  }

  return (
    <span className="inline-flex items-center gap-1 text-[10px] font-extrabold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-[#FF7A00]/20 text-[#FF9E44] border border-[#FF7A00]/40">
      <Flame className="w-3 h-3 fill-[#FF7A00] text-[#FF9E44]" />
      {heat.score === null ? 'Confidence not scored' : `Confidence ${heat.score} • ${heat.level}`}
    </span>
  );
}