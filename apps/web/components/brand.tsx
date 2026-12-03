import { cn } from "@/lib/utils";

/** Bundled company mark used until an admin uploads a logo in Settings. */
export const DEFAULT_BRAND_MARK = "/brand/ca-plus-tech-mark.png";

function initials(name: string): string {
  const letters = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
  return letters || "HR";
}

interface BrandProps {
  name: string;
  logoUrl: string | null;
  showName?: boolean;
  className?: string;
}

/** Organization logo (or brand mark / initials) and name, from Settings > Organization. */
export function Brand({ name, logoUrl, showName = true, className }: BrandProps) {
  const src = logoUrl || DEFAULT_BRAND_MARK;

  return (
    <span
      className={cn("flex min-w-0 items-center gap-2.5 font-semibold tracking-tight", className)}
      title={name}
    >
      {src ? (
        // Data URL from the API or static brand mark; next/image cannot optimise data URLs.
        // Keep natural aspect ratio — mark is wider than tall (circle + dash).
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt="" className="h-9 w-9 shrink-0 object-contain" />
      ) : (
        <span
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-brand text-sm text-primary-foreground shadow-glow-sm"
          aria-hidden
        >
          {initials(name)}
        </span>
      )}
      {showName && (
        <span className="min-w-0 text-sm leading-snug [overflow-wrap:anywhere]">{name}</span>
      )}
    </span>
  );
}
