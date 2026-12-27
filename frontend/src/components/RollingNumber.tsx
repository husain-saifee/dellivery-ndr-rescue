import { useEffect, useRef, useState } from "react";
import { useReducedMotion, useSpring } from "motion/react";

interface RollingNumberProps {
  value: number;
  format: (n: number) => string;
  className?: string;
}

export function RollingNumber({
  value,
  format,
  className,
}: RollingNumberProps) {
  const reduced = useReducedMotion();
  const spring = useSpring(reduced ? value : 0, {
    stiffness: 160,
    damping: 26,
    mass: 0.7,
  });
  const [display, setDisplay] = useState<string>(() =>
    format(reduced ? value : 0)
  );
  const lastRef = useRef<string>(display);

  useEffect(() => {
    if (reduced) {
      const next = format(value);
      lastRef.current = next;
      setDisplay(next);
      return;
    }
    spring.set(value);
  }, [value, reduced, spring, format]);

  useEffect(() => {
    if (reduced) return;
    return spring.on("change", (latest) => {
      const next = format(latest);
      if (next !== lastRef.current) {
        lastRef.current = next;
        setDisplay(next);
      }
    });
  }, [spring, reduced, format]);

  return <span className={className}>{display}</span>;
}
