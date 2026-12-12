"use client";

import { useEffect, useRef, useState } from "react";
import {
  createPelicanPreviewChannel,
  createPelicanPreviewDocument,
  fitPelicanArtwork,
  readPelicanSizeMessage,
  type PelicanArtworkSize,
  type PelicanPreviewMode,
} from "@/lib/pelican-preview";

const DEFAULT_VIEWPORT: PelicanArtworkSize = { width: 1024, height: 768 };

export function PelicanArtworkPreview({
  html,
  title,
  mode = "fit",
  interactive = true,
}: {
  html: string;
  title: string;
  mode?: PelicanPreviewMode;
  interactive?: boolean;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const channelRef = useRef("");
  const updatesRef = useRef(0);
  const lastSizeRef = useRef<PelicanArtworkSize>(DEFAULT_VIEWPORT);

  const [available, setAvailable] = useState<PelicanArtworkSize>({ width: 0, height: 0 });
  const [viewport, setViewport] = useState<PelicanArtworkSize>(DEFAULT_VIEWPORT);
  const [artwork, setArtwork] = useState<PelicanArtworkSize>(DEFAULT_VIEWPORT);
  const [srcdoc, setSrcdoc] = useState("");

  useEffect(() => {
    const container = containerRef.current;
    const resize = () => {
      if (container) setAvailable({ width: container.clientWidth, height: container.clientHeight });
    };
    resize();
    const observer = typeof ResizeObserver !== "undefined" && container ? new ResizeObserver(resize) : null;
    if (observer && container) observer.observe(container);
    const onMessage = (event: MessageEvent) => {
      if (updatesRef.current >= 60) return;
      const size = readPelicanSizeMessage(event, frameRef.current?.contentWindow ?? null, channelRef.current);
      if (!size) return;
      if (lastSizeRef.current.width === size.width && lastSizeRef.current.height === size.height) return;
      lastSizeRef.current = size;
      updatesRef.current += 1;
      setArtwork(size);
    };
    window.addEventListener("resize", resize);
    window.addEventListener("message", onMessage);

    // Prepare srcdoc only AFTER the message listener is attached so initial size messages are never missed.
    const channel = createPelicanPreviewChannel();
    channelRef.current = channel;
    updatesRef.current = 0;
    const prepared = createPelicanPreviewDocument(html, channel);
    lastSizeRef.current = prepared.viewport;
    setViewport(prepared.viewport);
    setArtwork(prepared.viewport);
    setSrcdoc(prepared.srcdoc);

    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", resize);
      window.removeEventListener("message", onMessage);
    };
  }, [html]);

  const fitted = fitPelicanArtwork(artwork, available, mode);
  const innerScale = fitPelicanArtwork(artwork, viewport, "fit").scale || 1;
  const scale = innerScale > 0 ? fitted.scale / innerScale : 1;

  return (
    <div
      ref={containerRef}
      className="relative h-full min-h-0 w-full min-w-0"
      style={{ overflow: mode === "actual" ? "auto" : "clip" }}
      data-testid="pelican-artwork-preview"
    >
      <div
        className="flex min-h-full min-w-full items-center justify-center"
        style={{
          width: `${Math.max(available.width, fitted.width)}px`,
          height: `${Math.max(available.height, fitted.height)}px`,
        }}
      >
        <div className="relative shrink-0 overflow-clip" style={{ width: `${fitted.width}px`, height: `${fitted.height}px` }}>
          {srcdoc ? (
            <iframe
              ref={frameRef}
              srcDoc={srcdoc}
              title={title}
              className="absolute left-0 top-0 block border-0"
              style={{
                width: `${viewport.width}px`,
                height: `${viewport.height}px`,
                transform: `scale(${scale})`,
                transformOrigin: "top left",
                pointerEvents: interactive ? "auto" : "none",
              }}
              tabIndex={interactive ? undefined : -1}
              sandbox="allow-scripts"
              referrerPolicy="no-referrer"
              scrolling="no"
            />
          ) : null}
        </div>
      </div>
    </div>
  );
}
