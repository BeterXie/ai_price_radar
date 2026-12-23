"use client";

import { useEffect, useRef, useState } from "react";
import {
  createPelicanPreviewChannel,
  createPelicanPreviewDocument,
  pelicanFrameLayout,
  readPelicanSizeMessage,
  type PelicanArtworkSize,
  type PelicanPreviewMode,
} from "@/lib/pelican-preview";

const DEFAULT_VIEWPORT: PelicanArtworkSize = { width: 1024, height: 768 };

// Single module-level message dispatcher avoids attaching N window listeners when
// multiple thumbnail previews are mounted on the /relays page.
const channelHandlers = new Map<string, (event: MessageEvent) => void>();
let messageListenerAttached = false;

function dispatchPreviewMessage(event: MessageEvent) {
  const data = event.data;
  if (!data || typeof data !== "object" || typeof (data as Record<string, unknown>).channel !== "string") return;
  const handler = channelHandlers.get((data as Record<string, unknown>).channel as string);
  if (handler) handler(event);
}

function registerChannelHandler(channel: string, handler: (event: MessageEvent) => void) {
  channelHandlers.set(channel, handler);
  if (!messageListenerAttached && typeof window !== "undefined") {
    window.addEventListener("message", dispatchPreviewMessage);
    messageListenerAttached = true;
  }
  return () => {
    channelHandlers.delete(channel);
    if (channelHandlers.size === 0 && messageListenerAttached && typeof window !== "undefined") {
      window.removeEventListener("message", dispatchPreviewMessage);
      messageListenerAttached = false;
    }
  };
}

export function PelicanArtworkPreview({
  html,
  title,
  mode = "fit",
  interactive = true,
  playing,
}: {
  html: string;
  title: string;
  mode?: PelicanPreviewMode;
  interactive?: boolean;
  playing?: boolean;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const channelRef = useRef("");
  const updatesRef = useRef(0);
  const lastSizeRef = useRef<PelicanArtworkSize>(DEFAULT_VIEWPORT);
  const pauseWhenIdle = !interactive;
  const effectivePlaying = playing ?? interactive;
  const playingRef = useRef(effectivePlaying);
  playingRef.current = effectivePlaying;

  const [available, setAvailable] = useState<PelicanArtworkSize>({ width: 0, height: 0 });
  const [viewport, setViewport] = useState<PelicanArtworkSize>(DEFAULT_VIEWPORT);
  const [artwork, setArtwork] = useState<PelicanArtworkSize>(DEFAULT_VIEWPORT);
  const [srcdoc, setSrcdoc] = useState("");

  useEffect(() => {
    const container = containerRef.current;
    const resize = () => {
      if (!container) return;
      const width = container.clientWidth;
      const height = container.clientHeight;
      setAvailable((prev) => (prev.width === width && prev.height === height ? prev : { width, height }));
    };
    resize();
    const observer = typeof ResizeObserver !== "undefined" && container ? new ResizeObserver(resize) : null;
    if (observer && container) observer.observe(container);
    else window.addEventListener("resize", resize);

    // Prepare srcdoc only AFTER the channel handler is registered so initial size messages are never missed.
    const channel = createPelicanPreviewChannel();
    channelRef.current = channel;
    updatesRef.current = 0;
    const unregisterMessage = registerChannelHandler(channel, (event) => {
      if (updatesRef.current >= 60) return;
      const size = readPelicanSizeMessage(event, frameRef.current?.contentWindow ?? null, channel);
      if (!size) return;
      if (lastSizeRef.current.width === size.width && lastSizeRef.current.height === size.height) return;
      lastSizeRef.current = size;
      updatesRef.current += 1;
      setArtwork(size);
    });

    const prepared = createPelicanPreviewDocument(html, channel, { pauseWhenIdle });
    lastSizeRef.current = prepared.viewport;
    setViewport(prepared.viewport);
    setArtwork(prepared.viewport);
    setSrcdoc(prepared.srcdoc);

    return () => {
      observer?.disconnect();
      if (!observer) window.removeEventListener("resize", resize);
      unregisterMessage();
    };
  }, [html, pauseWhenIdle]);

  useEffect(() => {
    if (!pauseWhenIdle) return;
    const target = frameRef.current?.contentWindow;
    const channel = channelRef.current;
    if (!target || !channel) return;
    target.postMessage({ type: "pelican-preview:play", channel, playing: effectivePlaying }, "*");
  }, [effectivePlaying, pauseWhenIdle, srcdoc]);

  const fitted = pelicanFrameLayout(viewport, artwork, available, mode);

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
                width: `${fitted.frameWidth}px`,
                height: `${fitted.frameHeight}px`,
                transform: `scale(${fitted.frameScale})`,
                transformOrigin: "top left",
                pointerEvents: interactive ? "auto" : "none",
              }}
              onLoad={() => {
                if (!pauseWhenIdle || !playingRef.current) return;
                frameRef.current?.contentWindow?.postMessage(
                  { type: "pelican-preview:play", channel: channelRef.current, playing: true },
                  "*",
                );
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
