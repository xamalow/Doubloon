"use client";

// Tabs whose active marker slides from one item to the next instead of jumping.
import Link from "next/link";
import { useLayoutEffect, useRef, useState } from "react";

export interface SlidingItem {
  href: string;
  label: string;
  on: boolean;
}

export function SlidingNav({ items, className = "", pillClassName, activeText = "text-foreground", idleText = "text-muted hover:text-foreground", itemClassName = "px-3.5 py-2" }: {
  items: SlidingItem[];
  className?: string;
  pillClassName: string;
  activeText?: string;
  idleText?: string;
  itemClassName?: string;
}) {
  const refs = useRef<(HTMLAnchorElement | null)[]>([]);
  const [pill, setPill] = useState<{ left: number; width: number } | null>(null);
  const active = items.findIndex((i) => i.on);

  useLayoutEffect(() => {
    const el = refs.current[active];
    setPill(el ? { left: el.offsetLeft, width: el.offsetWidth } : null);
  }, [active, items.length]);

  return (
    <nav className={`relative flex ${className}`}>
      {pill && (
        <span
          aria-hidden="true"
          className={`absolute top-1 bottom-1 rounded-lg transition-[left,width] duration-300 ease-[cubic-bezier(0.2,0.8,0.2,1)] ${pillClassName}`}
          style={{ left: pill.left, width: pill.width }}
        />
      )}
      {items.map((it, i) => (
        <Link
          key={it.href}
          href={it.href}
          ref={(el) => {
            refs.current[i] = el;
          }}
          className={`relative z-10 shrink-0 rounded-lg transition-colors duration-300 ${itemClassName} ${it.on ? activeText : idleText}`}
        >
          {it.label}
        </Link>
      ))}
    </nav>
  );
}
