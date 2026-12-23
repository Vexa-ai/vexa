import { BRAND } from "../platform/brand";

/** The mark of the product, as this build is branded. */
export function BrandLogo({ size = 28, className = "r-md" }: { size?: number; className?: string }) {
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={BRAND.logo} alt={BRAND.name} width={size} height={size} className={`vx-brand-logo ${className}`} />;
}
