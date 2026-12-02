import { useEffect, useRef } from "react";

type Props = {
  videoId: string;
  title: string;
  loop: boolean;
  onEnded: () => void;
};

type YtPlayer = {
  destroy: () => void;
};

type YtPlayerEvent = {
  data: number;
};

type YtNamespace = {
  Player: new (
    element: HTMLElement | string,
    options: {
      videoId: string;
      width?: string | number;
      height?: string | number;
      playerVars?: Record<string, string | number>;
      events?: {
        onStateChange?: (event: YtPlayerEvent) => void;
      };
    },
  ) => YtPlayer;
  PlayerState: { ENDED: number };
};

declare global {
  interface Window {
    YT?: YtNamespace;
    onYouTubeIframeAPIReady?: () => void;
  }
}

let apiPromise: Promise<YtNamespace> | null = null;

function loadYoutubeApi(): Promise<YtNamespace> {
  if (window.YT?.Player) {
    return Promise.resolve(window.YT);
  }
  if (apiPromise) {
    return apiPromise;
  }
  apiPromise = new Promise((resolve, reject) => {
    const prior = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => {
      try {
        prior?.();
      } catch {
        // ignore prior handler errors
      }
      if (window.YT?.Player) {
        resolve(window.YT);
      } else {
        reject(new Error("YouTube IFrame API failed to load"));
      }
    };
    if (!document.getElementById("mf-youtube-iframe-api")) {
      const tag = document.createElement("script");
      tag.id = "mf-youtube-iframe-api";
      tag.src = "https://www.youtube.com/iframe_api";
      tag.async = true;
      tag.onerror = () => reject(new Error("Could not load YouTube IFrame API"));
      document.head.appendChild(tag);
    }
  });
  return apiPromise;
}

function youtubeIdFromUrl(url: string): string | null {
  const raw = (url || "").trim();
  if (!raw) return null;
  try {
    const withScheme = raw.includes("://") ? raw : `https://${raw}`;
    const parsed = new URL(withScheme);
    const host = parsed.hostname.replace(/^www\./, "");
    if (host === "youtu.be") {
      const id = parsed.pathname.split("/").filter(Boolean)[0] ?? "";
      return /^[\w-]{6,32}$/.test(id) ? id : null;
    }
    if (host.endsWith("youtube.com") || host.endsWith("youtube-nocookie.com")) {
      const v = parsed.searchParams.get("v");
      if (v && /^[\w-]{6,32}$/.test(v)) return v;
      const parts = parsed.pathname.split("/").filter(Boolean);
      const marker = parts.findIndex((part) =>
        ["embed", "shorts", "live"].includes(part),
      );
      const candidate = marker >= 0 ? parts[marker + 1] : undefined;
      if (candidate && /^[\w-]{6,32}$/.test(candidate)) {
        return candidate;
      }
    }
  } catch {
    return null;
  }
  return null;
}

/** Resolve a YouTube video id from a watch URL or embed URL. */
export function resolveYoutubeVideoId(
  youtubeUrl: string,
  embedUrl?: string | null,
): string | null {
  return youtubeIdFromUrl(youtubeUrl) || (embedUrl ? youtubeIdFromUrl(embedUrl) : null);
}

/**
 * YouTube player that reports when the clip ends so the lobby playlist can advance.
 */
export function LobbyYoutubePlayer({ videoId, title, loop, onEnded }: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const playerRef = useRef<YtPlayer | null>(null);
  const onEndedRef = useRef(onEnded);

  useEffect(() => {
    onEndedRef.current = onEnded;
  }, [onEnded]);

  useEffect(() => {
    let cancelled = false;
    const host = hostRef.current;
    if (!host || !videoId) return;

    void loadYoutubeApi()
      .then((YT) => {
        if (cancelled || !hostRef.current) return;
        playerRef.current?.destroy();
        playerRef.current = null;
        hostRef.current.replaceChildren();
        const mount = document.createElement("div");
        hostRef.current.appendChild(mount);
        playerRef.current = new YT.Player(mount, {
          videoId,
          width: "100%",
          height: "100%",
          playerVars: {
            autoplay: 1,
            mute: 1,
            rel: 0,
            modestbranding: 1,
            playsinline: 1,
            ...(loop ? { loop: 1, playlist: videoId } : {}),
          },
          events: {
            onStateChange: (event) => {
              // Native loop handles replay; only notify for advance/manual.
              if (!loop && event.data === YT.PlayerState.ENDED) {
                onEndedRef.current();
              }
            },
          },
        });
      })
      .catch(() => {
        // Fallback: static embed without end events.
        if (cancelled || !hostRef.current) return;
        const iframe = document.createElement("iframe");
        iframe.title = title;
        iframe.className = "absolute inset-0 h-full w-full border-0";
        iframe.allow =
          "accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share";
        iframe.allowFullscreen = true;
        iframe.referrerPolicy = "strict-origin-when-cross-origin";
        const loopQs = loop ? `&loop=1&playlist=${encodeURIComponent(videoId)}` : "";
        iframe.src =
          `https://www.youtube-nocookie.com/embed/${encodeURIComponent(videoId)}` +
          `?autoplay=1&mute=1&rel=0&modestbranding=1&playsinline=1${loopQs}`;
        hostRef.current.replaceChildren(iframe);
      });

    return () => {
      cancelled = true;
      playerRef.current?.destroy();
      playerRef.current = null;
    };
  }, [videoId, loop, title]);

  return (
    <div
      ref={hostRef}
      className="absolute inset-0 h-full w-full [&>div]:h-full [&>div]:w-full [&_iframe]:h-full [&_iframe]:w-full [&_iframe]:border-0"
      aria-label={title}
    />
  );
}
