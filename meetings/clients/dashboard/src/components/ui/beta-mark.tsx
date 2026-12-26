/** Not finished: words may be missing. */
export function BetaMark({ className = "" }: { className?: string }) {
  return (
    <span className={`rounded border border-current px-1.5 text-[10px] font-semibold uppercase leading-4 tracking-wide ${className}`}>
      Beta
    </span>
  );
}
