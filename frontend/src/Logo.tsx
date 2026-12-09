// DeepDance-Logo von ControlMyMiner: dasselbe Bild wie im App Store und als Tab-Symbol (public/favicon.svg).
export function Logo({ size = 44 }: { size?: number }) {
  return <img className="logo" src="/favicon.svg" width={size} height={size} alt="" aria-hidden="true" decoding="async" />;
}

export const BRAND_NAME = "DeepDance ControlMyMiner";
