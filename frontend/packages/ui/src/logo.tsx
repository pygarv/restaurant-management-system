import { useId } from "react";

/** The product mark: a bowl (the food) with a spark rising from it (the AI). Master file: docs/assets/logo.svg. */
export function LogoMark({ className = "brand__mark" }: { className?: string }) {
  const id = useId();
  const tile = `${id}-tile`;
  const sheen = `${id}-sheen`;
  return (
    <svg className={className} viewBox="0 0 64 64" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={tile} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#FFC25C" />
          <stop offset="0.55" stopColor="#F59A23" />
          <stop offset="1" stopColor="#D9661A" />
        </linearGradient>
        <linearGradient id={sheen} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#FFFFFF" stopOpacity="0.45" />
          <stop offset="0.5" stopColor="#FFFFFF" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="18" fill={`url(#${tile})`} />
      <rect width="64" height="64" rx="18" fill={`url(#${sheen})`} />
      <path d="M13 35h38a19 19 0 0 1-38 0z" fill="#FFFFFF" />
      <rect x="25" y="51" width="14" height="3.5" rx="1.75" fill="#FFFFFF" />
      <path d="M32 9c.9 7.2 2.9 9.2 10 10-7.1.8-9.1 2.8-10 10-.9-7.2-2.9-9.2-10-10 7.1-.8 9.1-2.8 10-10z" fill="#FFFFFF" />
      <path d="M45.5 8c.35 2.6 1.1 3.35 3.5 3.5-2.4.15-3.15.9-3.5 3.5-.35-2.6-1.1-3.35-3.5-3.5 2.4-.15 3.15-.9 3.5-3.5z" fill="#FFFFFF" fillOpacity="0.85" />
      <circle cx="19.5" cy="14" r="1.8" fill="#FFFFFF" fillOpacity="0.7" />
    </svg>
  );
}
