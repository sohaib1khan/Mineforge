import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Icon, Icons } from "../../components/icons";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import {
  ApiError,
  addLobbyTvYoutube,
  fetchLobbyTv,
  moveLobbyTvItem,
  removeLobbyTvItem,
  updateLobbyTv,
  uploadLobbyTv,
} from "../../lib/api";
import type {
  LobbyTvItem,
  LobbyTvPlaybackMode,
  LobbyTvResponse,
  LobbyTvUpdate,
} from "../../lib/types";
import { LobbyYoutubePlayer, resolveYoutubeVideoId } from "./LobbyYoutubePlayer";

type Props = {
  isAdmin: boolean;
};

const PLAYBACK_OPTIONS: Array<{
  id: LobbyTvPlaybackMode;
  label: string;
  detail: string;
}> = [
  {
    id: "next",
    label: "Rotate to next",
    detail: "When a clip ends, play the next item (loops the playlist).",
  },
  {
    id: "replay",
    label: "Replay current",
    detail: "When a clip ends, restart the same video.",
  },
  {
    id: "manual",
    label: "Manual only",
    detail: "Stop at the end — use Prev / Next yourself.",
  },
];

export function LobbyMonitor({ isAdmin }: Props) {
  const queryClient = useQueryClient();
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("Lobby TV");
  const [enabled, setEnabled] = useState(false);
  const [playbackMode, setPlaybackMode] = useState<LobbyTvPlaybackMode>("next");
  const [splashEnabled, setSplashEnabled] = useState(true);
  const [splashMessage, setSplashMessage] = useState(
    "Welcome to MineForge.\nYour host welcomes you.",
  );
  const [youtubeUrl, setYoutubeUrl] = useState("");
  const [youtubeLabel, setYoutubeLabel] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [mediaEpoch, setMediaEpoch] = useState(0);

  const query = useQuery({
    queryKey: ["lobby-tv"],
    queryFn: async () => {
      const data = await fetchLobbyTv();
      setTitle(data.title);
      setEnabled(data.enabled);
      setPlaybackMode(normalizePlaybackMode(data.playback_mode));
      setSplashEnabled(Boolean(data.splash_enabled));
      setSplashMessage(
        data.splash_message || "Welcome to MineForge.\nYour host welcomes you.",
      );
      return data;
    },
    refetchInterval: 20_000,
  });

  const items = query.data?.items ?? [];
  const itemCount = items.length;
  const mode = normalizePlaybackMode(query.data?.playback_mode ?? playbackMode);

  useEffect(() => {
    if (itemCount === 0) {
      setActiveIndex(0);
      return;
    }
    setActiveIndex((current) => Math.min(current, itemCount - 1));
  }, [itemCount]);

  const saveMutation = useMutation({
    mutationFn: (body: LobbyTvUpdate) => updateLobbyTv(body),
    onSuccess: async (saved) => {
      setMessage(saved.note ?? "Lobby TV saved.");
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ["lobby-tv"] });
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : "Save failed");
    },
  });

  const youtubeMutation = useMutation({
    mutationFn: () =>
      addLobbyTvYoutube({
        youtube_url: youtubeUrl,
        label: youtubeLabel.trim() || undefined,
      }),
    onSuccess: async (saved) => {
      setMessage(saved.note ?? "YouTube video added.");
      setError(null);
      setYoutubeUrl("");
      setYoutubeLabel("");
      setEnabled(true);
      await queryClient.invalidateQueries({ queryKey: ["lobby-tv"] });
      setActiveIndex(Math.max(0, (saved.item_count ?? 1) - 1));
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : "Could not add YouTube link");
    },
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) => uploadLobbyTv(file),
    onSuccess: async (saved) => {
      setMessage(saved.note ?? "Video uploaded.");
      setError(null);
      setEnabled(true);
      await queryClient.invalidateQueries({ queryKey: ["lobby-tv"] });
      setActiveIndex(Math.max(0, (saved.item_count ?? 1) - 1));
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : "Upload failed");
    },
  });

  const removeMutation = useMutation({
    mutationFn: (itemId: number) => removeLobbyTvItem(itemId),
    onSuccess: async (saved) => {
      setMessage(saved.note ?? "Removed from playlist.");
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ["lobby-tv"] });
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : "Remove failed");
    },
  });

  const moveMutation = useMutation({
    mutationFn: ({ itemId, direction }: { itemId: number; direction: "up" | "down" }) =>
      moveLobbyTvItem(itemId, direction),
    onSuccess: async (saved) => {
      setMessage(saved.note ?? "Playlist order updated.");
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ["lobby-tv"] });
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : "Reorder failed");
    },
  });

  function onSave(event: FormEvent) {
    event.preventDefault();
    saveMutation.mutate({
      enabled,
      title,
      playback_mode: playbackMode,
      splash_enabled: splashEnabled,
      splash_message: splashMessage,
    });
  }

  function onAddYoutube(event: FormEvent) {
    event.preventDefault();
    youtubeMutation.mutate();
  }

  function bumpMedia() {
    setMediaEpoch((value) => value + 1);
  }

  function goNext() {
    if (itemCount === 0) return;
    if (itemCount === 1) {
      bumpMedia();
      return;
    }
    setActiveIndex((current) => (current + 1) % itemCount);
  }

  function goPrev() {
    if (itemCount === 0) return;
    if (itemCount === 1) {
      bumpMedia();
      return;
    }
    setActiveIndex((current) => (current - 1 + itemCount) % itemCount);
  }

  function handleClipEnded() {
    if (mode === "manual") return;
    if (mode === "replay") {
      bumpMedia();
      return;
    }
    goNext();
  }

  const data = query.data;
  const activeItem = itemCount > 0 ? items[activeIndex] : undefined;

  return (
    <section className="space-y-4">
      <div className="space-y-2">
        <p className="inline-flex items-center gap-2 font-pixel text-sm tracking-wide text-primary">
          <Icon icon={Icons.Monitor} size={16} />
          Lobby monitor
        </p>
        <h2 className="text-lg text-text">{data?.title || "Lobby TV"}</h2>
        <p className="text-sm text-muted">
          Shared playlist for trailers, event clips, and YouTube videos.
        </p>
      </div>

      <MonitorFrame
        data={data}
        loading={query.isLoading}
        activeItem={activeItem}
        activeIndex={activeIndex}
        mediaEpoch={mediaEpoch}
        playbackMode={mode}
        onPrev={goPrev}
        onNext={goNext}
        onEnded={handleClipEnded}
      />

      {isAdmin ? (
        <div className="space-y-5 border-t border-border/70 pt-4">
          <div className="space-y-1">
            <h3 className="font-pixel text-sm text-text">Admin TV settings</h3>
            <p className="text-xs text-muted">
              Build a short playlist of YouTube links and uploads. Friends only see the
              screen.
            </p>
          </div>

          <form className="space-y-3" onSubmit={onSave}>
            <Input
              label="Screen title"
              name="lobby_tv_title"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              maxLength={128}
            />
            <label className="flex items-center justify-between gap-3 text-sm">
              <span className="text-text">Show on login page</span>
              <input
                type="checkbox"
                className="h-5 w-5"
                checked={enabled}
                onChange={(event) => setEnabled(event.target.checked)}
              />
            </label>

            <fieldset className="space-y-2">
              <legend className="font-pixel text-[11px] tracking-wide text-muted">
                When a video ends
              </legend>
              {PLAYBACK_OPTIONS.map((option) => (
                <label
                  key={option.id}
                  className="flex cursor-pointer items-start gap-2 text-sm"
                >
                  <input
                    type="radio"
                    className="mt-1"
                    name="lobby_tv_playback"
                    checked={playbackMode === option.id}
                    onChange={() => setPlaybackMode(option.id)}
                  />
                  <span>
                    <span className="block text-text">{option.label}</span>
                    <span className="block text-xs text-muted">{option.detail}</span>
                  </span>
                </label>
              ))}
            </fieldset>

            <label className="flex items-center justify-between gap-3 text-sm">
              <span className="text-text">Welcome splash on first view</span>
              <input
                type="checkbox"
                className="h-5 w-5"
                checked={splashEnabled}
                onChange={(event) => setSplashEnabled(event.target.checked)}
              />
            </label>
            {splashEnabled ? (
              <label className="block space-y-1 text-sm">
                <span className="text-muted">Splash message</span>
                <textarea
                  name="lobby_tv_splash"
                  className="min-h-[4.5rem] w-full rounded-md border border-border bg-bg px-3 py-2 text-sm text-text"
                  value={splashMessage}
                  maxLength={280}
                  onChange={(event) => setSplashMessage(event.target.value)}
                  placeholder={"Welcome to MineForge.\nYour host welcomes you."}
                />
              </label>
            ) : null}

            <Button type="submit" disabled={saveMutation.isPending}>
              {saveMutation.isPending ? "Saving…" : "Save TV settings"}
            </Button>
          </form>

          <form className="space-y-3" onSubmit={onAddYoutube}>
            <p className="font-pixel text-[11px] tracking-wide text-muted">
              Add YouTube
            </p>
            <Input
              label="YouTube URL"
              name="lobby_tv_youtube"
              placeholder="https://www.youtube.com/watch?v=…"
              value={youtubeUrl}
              onChange={(event) => setYoutubeUrl(event.target.value)}
              required
            />
            <Input
              label="Label (optional)"
              name="lobby_tv_youtube_label"
              placeholder="Trailer"
              value={youtubeLabel}
              onChange={(event) => setYoutubeLabel(event.target.value)}
              maxLength={128}
            />
            <Button type="submit" disabled={youtubeMutation.isPending || !youtubeUrl}>
              {youtubeMutation.isPending ? "Adding…" : "Add YouTube to playlist"}
            </Button>
          </form>

          <div className="space-y-2">
            <p className="font-pixel text-[11px] tracking-wide text-muted">
              Add upload
            </p>
            <input
              type="file"
              accept="video/mp4,video/webm,video/ogg,.mp4,.webm,.ogg,.ogv"
              className="block w-full text-sm text-muted file:mr-3 file:rounded-md file:border-0 file:bg-primary file:px-3 file:py-2 file:text-sm file:text-bg"
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) uploadMutation.mutate(file);
                event.target.value = "";
              }}
            />
            <p className="text-xs text-muted">
              MP4, WebM, or OGG up to 256&nbsp;MB. Each upload is added to the playlist.
            </p>
          </div>

          <PlaylistEditor
            items={items}
            busy={
              removeMutation.isPending ||
              moveMutation.isPending ||
              uploadMutation.isPending
            }
            onPlay={(index) => {
              setActiveIndex(index);
              bumpMedia();
            }}
            onRemove={(id) => removeMutation.mutate(id)}
            onMove={(id, direction) => moveMutation.mutate({ itemId: id, direction })}
          />

          {error ? (
            <p className="text-sm text-danger" role="alert">
              {error}
            </p>
          ) : null}
          {message ? <p className="text-sm text-primary">{message}</p> : null}
        </div>
      ) : null}
    </section>
  );
}

function normalizePlaybackMode(value: string | undefined): LobbyTvPlaybackMode {
  if (value === "manual" || value === "replay" || value === "next") {
    return value;
  }
  return "next";
}

function PlaylistEditor({
  items,
  busy,
  onPlay,
  onRemove,
  onMove,
}: {
  items: LobbyTvItem[];
  busy: boolean;
  onPlay: (index: number) => void;
  onRemove: (id: number) => void;
  onMove: (id: number, direction: "up" | "down") => void;
}) {
  if (items.length === 0) {
    return (
      <p className="text-sm text-muted">
        Playlist is empty. Add a YouTube link or upload above.
      </p>
    );
  }

  return (
    <div className="space-y-2">
      <p className="font-pixel text-[11px] tracking-wide text-muted">
        Playlist ({items.length})
      </p>
      <ul className="space-y-2">
        {items.map((item, index) => (
          <li
            key={item.id}
            className="flex items-center gap-2 border border-border/80 bg-surface/60 px-2 py-2"
          >
            <button
              type="button"
              className="min-w-0 flex-1 text-left"
              onClick={() => onPlay(index)}
            >
              <span className="block truncate text-sm text-text">
                {item.label || (item.kind === "youtube" ? "YouTube" : "Upload")}
              </span>
              <span className="block text-[11px] uppercase tracking-wide text-muted">
                {item.kind}
              </span>
            </button>
            <div className="flex shrink-0 items-center gap-1">
              <button
                type="button"
                className="border border-border px-1.5 py-1 text-muted disabled:opacity-40"
                disabled={busy || index === 0}
                aria-label="Move up"
                onClick={() => onMove(item.id, "up")}
              >
                <Icon icon={Icons.ChevronUp} size={14} />
              </button>
              <button
                type="button"
                className="border border-border px-1.5 py-1 text-muted disabled:opacity-40"
                disabled={busy || index === items.length - 1}
                aria-label="Move down"
                onClick={() => onMove(item.id, "down")}
              >
                <Icon icon={Icons.ChevronDown} size={14} />
              </button>
              <button
                type="button"
                className="border border-border px-1.5 py-1 text-danger disabled:opacity-40"
                disabled={busy}
                aria-label="Remove"
                onClick={() => onRemove(item.id)}
              >
                <Icon icon={Icons.Close} size={14} />
              </button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function MonitorFrame({
  data,
  loading,
  activeItem,
  activeIndex,
  mediaEpoch,
  playbackMode,
  onPrev,
  onNext,
  onEnded,
}: {
  data: LobbyTvResponse | undefined;
  loading: boolean;
  activeItem: LobbyTvItem | undefined;
  activeIndex: number;
  mediaEpoch: number;
  playbackMode: LobbyTvPlaybackMode;
  onPrev: () => void;
  onNext: () => void;
  onEnded: () => void;
}) {
  const itemCount = data?.items.length ?? 0;
  const youtubeId =
    activeItem?.kind === "youtube"
      ? resolveYoutubeVideoId(activeItem.youtube_url, activeItem.youtube_embed_url)
      : null;
  const [splashPhase, setSplashPhase] = useState<"idle" | "show" | "done">("idle");
  const splashPhaseRef = useRef(splashPhase);
  splashPhaseRef.current = splashPhase;

  useEffect(() => {
    if (loading || !data) return;

    // Missing splash_enabled (older cached payloads) should still greet.
    const shouldSplash = Boolean(data.enabled) && data.splash_enabled !== false;
    if (!shouldSplash) {
      setSplashPhase("done");
      return;
    }
    if (splashPhaseRef.current === "done") return;

    setSplashPhase("show");
    const fadeTimer = window.setTimeout(() => {
      setSplashPhase("done");
    }, 5500);

    return () => {
      window.clearTimeout(fadeTimer);
    };
  }, [loading, data?.enabled, data?.splash_enabled]);

  const showSplash = splashPhase === "show";
  const mediaReady = splashPhase === "done";
  const playing =
    Boolean(data?.enabled) &&
    mediaReady &&
    Boolean(
      activeItem &&
      ((activeItem.kind === "youtube" && youtubeId) ||
        (activeItem.kind === "upload" && activeItem.media_url)),
    );
  const splashLines = (data?.splash_message || "")
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean);

  return (
    <div className="mf-lobby-tv">
      <div className="mf-lobby-tv__bezel">
        <div className="mf-lobby-tv__topbar">
          <span className="font-pixel text-[11px] tracking-wide text-[#d7c6a0]">
            {data?.title || "Lobby TV"}
          </span>
          <span
            className={`inline-flex items-center gap-1.5 font-pixel text-[10px] tracking-wide ${
              playing || showSplash ? "text-[#7dff8a]" : "text-[#8a7a62]"
            }`}
          >
            <span
              className={`h-2 w-2 ${
                playing || showSplash ? "bg-[#7dff8a] mf-status-pulse" : "bg-[#5a4d3a]"
              }`}
            />
            {showSplash ? "WELCOME" : playing ? "ON AIR" : "STANDBY"}
          </span>
        </div>

        <div className="mf-lobby-tv__screen">
          {loading ? (
            <p className="absolute inset-0 flex items-center justify-center text-sm text-[#9a8b72]">
              Loading monitor…
            </p>
          ) : null}

          {!loading &&
          mediaReady &&
          data?.enabled &&
          activeItem?.kind === "youtube" &&
          youtubeId ? (
            <LobbyYoutubePlayer
              key={`yt-${activeItem.id}-${mediaEpoch}`}
              videoId={youtubeId}
              title={activeItem.label || data.title || "Lobby TV"}
              loop={playbackMode === "replay"}
              onEnded={onEnded}
            />
          ) : null}

          {!loading &&
          mediaReady &&
          data?.enabled &&
          activeItem?.kind === "upload" &&
          activeItem.media_url ? (
            <video
              key={`up-${activeItem.id}-${mediaEpoch}-${data.updated_at ?? ""}`}
              className="absolute inset-0 h-full w-full object-contain"
              src={activeItem.media_url}
              controls
              autoPlay
              muted
              playsInline
              loop={playbackMode === "replay"}
              onEnded={playbackMode === "replay" ? undefined : onEnded}
            />
          ) : null}

          {!loading && mediaReady && !playing ? (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 px-6 text-center">
              <div className="mf-lobby-tv__static" aria-hidden />
              <Icon
                icon={Icons.Monitor}
                size={28}
                className="relative text-[#9a8b72]"
              />
              <p className="relative text-sm text-[#cbb892]">
                Nothing queued yet. An admin can add YouTube links or uploads after
                signing in.
              </p>
            </div>
          ) : null}

          {showSplash ? (
            <div className="mf-lobby-tv__splash" role="status">
              <p className="mf-lobby-tv__splash-brand">MineForge</p>
              <div className="mf-lobby-tv__splash-copy">
                {splashLines.map((line) => (
                  <p key={line}>{line}</p>
                ))}
              </div>
              <button
                type="button"
                className="mf-lobby-tv__splash-skip"
                onClick={() => setSplashPhase("done")}
              >
                Tap to continue
              </button>
            </div>
          ) : null}
        </div>

        <div className="mf-lobby-tv__controls">
          <button
            type="button"
            className="mf-lobby-tv__btn"
            onClick={onPrev}
            disabled={itemCount < 2}
            aria-label="Previous video"
          >
            <Icon icon={Icons.ChevronLeft} size={16} />
            Prev
          </button>
          <span className="font-pixel text-[10px] tracking-wide text-[#cbb892]">
            {itemCount > 0 ? `${activeIndex + 1} / ${itemCount}` : "0 / 0"}
          </span>
          <button
            type="button"
            className="mf-lobby-tv__btn"
            onClick={onNext}
            disabled={itemCount < 2}
            aria-label="Next video"
          >
            Next
            <Icon icon={Icons.Chevron} size={16} />
          </button>
        </div>
      </div>
      <div className="mf-lobby-tv__stand" aria-hidden />
    </div>
  );
}
