export function Logo({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="#0f766e" />
      <path d="M8 15.5 16 9l8 6.5V24H8z" fill="none" stroke="#fff" strokeWidth="2" strokeLinejoin="round" />
      <circle cx="16" cy="17" r="1.6" fill="#f0ad3c" />
      <path d="M16 18.6V22" stroke="#f0ad3c" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}
