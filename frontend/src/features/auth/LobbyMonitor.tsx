import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Icon, Icons } from "../../components/icons";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import {
  ApiError,
  clearLobbyTvUpload,
  fetchLobbyTv,
  updateLobbyTv,
  uploadLobbyTv,
} from "../../lib/api";
import type { LobbyTvResponse, LobbyTvUpdate } from "../../lib/types";

type Props = {
  isAdmin: boolean;
};

export function LobbyMonitor({ isAdmin }: Props) {
  const queryClient = useQueryClient();
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("Lobby TV");
  const [enabled, setEnabled] = useState(false);
  const [sourceType, setSourceType] = useState<"none" | "youtube" | "upload">("none");
  const [youtubeUrl, setYoutubeUrl] = useState("");

  const query = useQuery({
    queryKey: ["lobby-tv"],
    queryFn: async () => {
      const data = await fetchLobbyTv();
      setTitle(data.title);
      setEnabled(data.enabled);
      setSourceType(
        data.source_type === "youtube" || data.source_type === "upload"
          ? data.source_type
          : "none",
      );
      setYoutubeUrl(data.youtube_url);
      return data;
    },
    refetchInterval: 20_000,
  });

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

  const uploadMutation = useMutation({
    mutationFn: (file: File) => uploadLobbyTv(file),
    onSuccess: async (saved) => {
      setMessage(saved.note ?? "Video uploaded.");
      setError(null);
      setSourceType("upload");
      setEnabled(true);
      await queryClient.invalidateQueries({ queryKey: ["lobby-tv"] });
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : "Upload failed");
    },
  });

  const clearMutation = useMutation({
    mutationFn: clearLobbyTvUpload,
    onSuccess: async (saved) => {
      setMessage(saved.note ?? "Upload removed.");
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ["lobby-tv"] });
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : "Clear failed");
    },
  });

  function onSave(event: FormEvent) {
    event.preventDefault();
    saveMutation.mutate({
      enabled,
      title,
      source_type: sourceType,
      youtube_url: youtubeUrl,
    });
  }

  const data = query.data;

  return (
    <section className="space-y-4">
      <div className="space-y-2">
        <p className="inline-flex items-center gap-2 font-pixel text-sm tracking-wide text-primary">
          <Icon icon={Icons.Monitor} size={16} />
          Lobby monitor
        </p>
        <h2 className="text-lg text-text">{data?.title || "Lobby TV"}</h2>
        <p className="text-sm text-muted">
          A shared screen for trailers, event videos, or a YouTube live link while
          friends sign in.
        </p>
      </div>

      <MonitorFrame data={data} loading={query.isLoading} />

      {isAdmin ? (
        <form className="space-y-4 border-t border-border/70 pt-4" onSubmit={onSave}>
          <div className="space-y-1">
            <h3 className="font-pixel text-sm text-text">Admin TV settings</h3>
            <p className="text-xs text-muted">
              Sign in as admin on this page to change what the monitor plays. Friends
              only see the screen — there is no public upload.
            </p>
          </div>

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
            <legend className="text-sm text-muted">Source</legend>
            {(
              [
                { id: "none", label: "Off / none" },
                { id: "youtube", label: "YouTube link" },
                { id: "upload", label: "Uploaded video" },
              ] as const
            ).map((option) => (
              <label key={option.id} className="flex items-center gap-2 text-sm">
                <input
                  type="radio"
                  name="lobby_tv_source"
                  checked={sourceType === option.id}
                  onChange={() => setSourceType(option.id)}
                />
                <span>{option.label}</span>
              </label>
            ))}
          </fieldset>

          {sourceType === "youtube" ? (
            <Input
              label="YouTube URL"
              name="lobby_tv_youtube"
              placeholder="https://www.youtube.com/watch?v=…"
              value={youtubeUrl}
              onChange={(event) => setYoutubeUrl(event.target.value)}
            />
          ) : null}

          {sourceType === "upload" ? (
            <div className="space-y-2">
              <input
                type="file"
                accept="video/mp4,video/webm,video/ogg,.mp4,.webm,.ogg,.ogv"
                className="block w-full text-sm text-muted file:mr-3 file:rounded-md file:border-0 file:bg-primary file:px-3 file:py-2 file:text-sm file:text-bg"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) uploadMutation.mutate(file);
                }}
              />
              <p className="text-xs text-muted">
                MP4, WebM, or OGG up to 256&nbsp;MB. Upload replaces the current file
                and turns the monitor on.
              </p>
              {data?.has_upload ? (
                <Button
                  type="button"
                  variant="secondary"
                  disabled={clearMutation.isPending}
                  onClick={() => clearMutation.mutate()}
                >
                  Remove uploaded video
                </Button>
              ) : null}
            </div>
          ) : null}

          {error ? (
            <p className="text-sm text-danger" role="alert">
              {error}
            </p>
          ) : null}
          {message ? <p className="text-sm text-primary">{message}</p> : null}

          <Button
            type="submit"
            disabled={saveMutation.isPending || uploadMutation.isPending}
          >
            {saveMutation.isPending ? "Saving…" : "Save TV settings"}
          </Button>
        </form>
      ) : null}
    </section>
  );
}

function MonitorFrame({
  data,
  loading,
}: {
  data: LobbyTvResponse | undefined;
  loading: boolean;
}) {
  const playing =
    Boolean(data?.enabled) &&
    ((data?.source_type === "youtube" && data.youtube_embed_url) ||
      (data?.source_type === "upload" && data.media_url));

  return (
    <div className="overflow-hidden rounded-md border border-border bg-bg/80 shadow-[var(--shadow-soft)]">
      <div className="flex items-center justify-between gap-2 border-b border-border/70 px-3 py-2">
        <span className="font-pixel text-[11px] tracking-wide text-muted">TV</span>
        <span
          className={`inline-flex items-center gap-1.5 text-[11px] ${
            playing ? "text-primary" : "text-muted"
          }`}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              playing ? "bg-primary mf-status-pulse" : "bg-border"
            }`}
          />
          {playing ? "Live" : "Standby"}
        </span>
      </div>
      <div className="relative aspect-video bg-black/80">
        {loading ? (
          <p className="absolute inset-0 flex items-center justify-center text-sm text-muted">
            Loading monitor…
          </p>
        ) : null}
        {!loading &&
        data?.enabled &&
        data.source_type === "youtube" &&
        data.youtube_embed_url ? (
          <iframe
            title={data.title || "Lobby TV"}
            src={data.youtube_embed_url}
            className="absolute inset-0 h-full w-full border-0"
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
            allowFullScreen
            referrerPolicy="strict-origin-when-cross-origin"
          />
        ) : null}
        {!loading &&
        data?.enabled &&
        data.source_type === "upload" &&
        data.media_url ? (
          <video
            key={data.updated_at ?? data.media_url}
            className="absolute inset-0 h-full w-full object-contain"
            src={data.media_url}
            controls
            autoPlay
            muted
            loop
            playsInline
          />
        ) : null}
        {!loading && !playing ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 px-6 text-center">
            <Icon icon={Icons.Monitor} size={28} className="text-muted" />
            <p className="text-sm text-muted">
              Nothing on the monitor yet. An admin can add a YouTube link or upload a
              video here after signing in.
            </p>
          </div>
        ) : null}
      </div>
    </div>
  );
}
