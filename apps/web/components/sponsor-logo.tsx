"use client";

import { useEffect, useRef, useState } from "react";

export function SponsorLogo({ src, name }: { src?: string | null; name: string }) {
  const [failed, setFailed] = useState(false);
  const imgRef = useRef<HTMLImageElement>(null);
  const initial = (name.trim().slice(0, 1) || "赞").toUpperCase();

  useEffect(() => {
    setFailed(false);
    const img = imgRef.current;
    if (img && img.complete && img.naturalWidth === 0) {
      setFailed(true);
    }
  }, [src]);

  if (!src || failed) {
    return <span className="sponsor-logo" aria-hidden="true">{initial}</span>;
  }

  return (
    <span className="sponsor-logo" aria-hidden="true">
      <img
        ref={imgRef}
        src={src}
        alt=""
        width={40}
        height={40}
        decoding="async"
        onError={() => setFailed(true)}
      />
    </span>
  );
}
