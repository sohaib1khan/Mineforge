import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { ApiError, fetchWorldOptions, updateWorldOptions } from "../../lib/api";
import type { ExperimentOption } from "../../lib/types";

type Props = {
  onMessage: (message: string) => void;
  onError: (message: string) => void;
};

const GROUPS: { id: string; title: string }[] = [
  { id: "experiments", title: "Experiments" },
  { id: "creators", title: "Add-on creators" },
];

function flagsFrom(items: ExperimentOption[]): Record<string, boolean> {
  return Object.fromEntries(items.map((item) => [item.key, item.enabled]));
}

function Switch({
  checked,
  label,
  onChange,
}: {
  checked: boolean;
  label: string;
  onChange: (next: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={`${label}: ${checked ? "on" : "off"}`}
      onClick={() => onChange(!checked)}
      className={`mt-0.5 inline-flex shrink-0 items-center gap-2 rounded-md border px-2 py-1.5 transition-colors duration-[var(--motion-fast)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${
        checked
          ? "border-primary/70 bg-primary/20 text-primary"
          : "border-border bg-surface/80 text-muted"
      }`}
    >
      <span
        aria-hidden
        className={`relative h-6 w-11 rounded-full border transition-colors duration-[var(--motion-fast)] ${
          checked ? "border-primary bg-primary" : "border-border bg-bg"
        }`}
      >
        <span
          className={`absolute top-1 left-1 h-3.5 w-3.5 rounded-full bg-text transition-transform duration-[var(--motion-fast)] ease-[var(--ease-out)] ${
            checked ? "translate-x-5" : "translate-x-0"
          }`}
        />
      </span>
      <span className="min-w-8 text-left font-pixel text-[11px] tracking-wide">
        {checked ? "On" : "Off"}
      </span>
    </button>
  );
}

export function WorldOptionsCard({ onMessage, onError }: Props) {
  const queryClient = useQueryClient();
  const [radius, setRadius] = useState("10");
  const [cheats, setCheats] = useState(false);
  const [education, setEducation] = useState(false);
  const [flags, setFlags] = useState<Record<string, boolean>>({});
  const [saving, setSaving] = useState(false);

  const query = useQuery({
    queryKey: ["world-options"],
    queryFn: async () => {
      const data = await fetchWorldOptions();
      setRadius(String(data.spawn_radius));
      setCheats(data.cheats_enabled);
      setEducation(data.education_edition);
      setFlags(flagsFrom(data.experiments));
      return data;
    },
  });

  async function onSave(event: FormEvent) {
    event.preventDefault();
    const parsed = Number(radius);
    if (!Number.isInteger(parsed) || parsed < 0 || parsed > 128) {
      onError("Respawn radius must be a whole number from 0 to 128.");
      return;
    }
    const turningOn = (query.data?.experiments ?? []).some(
      (item) => flags[item.key] && !item.enabled,
    );
    if (
      turningOn &&
      !window.confirm(
        "Turning an experiment on disables achievements for this world. Bedrock will restart. Continue?",
      )
    ) {
      return;
    }
    setSaving(true);
    try {
      const saved = await updateWorldOptions({
        spawn_radius: parsed,
        cheats_enabled: cheats,
        education_edition: education,
        experiments: flags,
      });
      setRadius(String(saved.spawn_radius));
      setCheats(saved.cheats_enabled);
      setEducation(saved.education_edition);
      setFlags(flagsFrom(saved.experiments));
      onMessage(saved.note?.trim() || "World options saved.");
      onError("");
      await queryClient.invalidateQueries({ queryKey: ["world-options"] });
      await queryClient.invalidateQueries({ queryKey: ["server-properties"] });
      await queryClient.invalidateQueries({ queryKey: ["server-status"] });
      await queryClient.invalidateQueries({ queryKey: ["worlds"] });
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  const experiments = query.data?.experiments ?? [];

  return (
    <form
      className="space-y-4 rounded-md border border-border bg-surface/70 p-4"
      onSubmit={onSave}
    >
      <div className="space-y-1">
        <h2 className="text-lg">World options</h2>
        <p className="text-sm text-muted">
          The same toggles as the Bedrock world screen, for the active world
          {query.data?.level_name ? ` (${query.data.level_name})` : ""}. Saving restarts
          Bedrock so the world file is not overwritten.
        </p>
      </div>
      {query.isLoading ? (
        <p className="text-sm text-muted">Loading world options…</p>
      ) : null}
      {query.isError ? (
        <p className="text-sm text-danger">
          {query.error instanceof ApiError
            ? query.error.message
            : "Could not read world options."}
        </p>
      ) : null}

      <Input
        label="Respawn radius"
        name="spawn_radius"
        type="number"
        min={0}
        max={128}
        value={radius}
        onChange={(event) => setRadius(event.target.value)}
      />
      <p className="text-xs text-muted/80">
        Randomly respawn somewhere within this many blocks of where you died (max 128).
      </p>

      {GROUPS.map((group) => (
        <fieldset key={group.id} className="space-y-2">
          <legend className="font-pixel text-sm tracking-wide">{group.title}</legend>
          {experiments
            .filter((item) => item.group === group.id)
            .map((item) => (
              <div
                key={item.key}
                className="flex items-start justify-between gap-3 border-b border-border/60 py-2"
              >
                <span>
                  <span className="block text-sm text-text">{item.label}</span>
                  <span className="block text-xs text-muted">{item.description}</span>
                </span>
                <Switch
                  label={item.label}
                  checked={flags[item.key] ?? false}
                  onChange={(next) =>
                    setFlags((prev) => ({ ...prev, [item.key]: next }))
                  }
                />
              </div>
            ))}
        </fieldset>
      ))}

      <fieldset className="space-y-2">
        <legend className="font-pixel text-sm tracking-wide">Cheats</legend>
        <div className="flex items-start justify-between gap-3 border-b border-border/60 py-2">
          <span>
            <span className="block text-sm text-text">Activate cheats</span>
            <span className="block text-xs text-muted">
              Get access to Minecraft&apos;s built-in cheat system. Also sets
              allow-cheats for operators.
            </span>
          </span>
          <Switch label="Activate cheats" checked={cheats} onChange={setCheats} />
        </div>
        <div className="flex items-start justify-between gap-3 border-b border-border/60 py-2">
          <span>
            <span className="block text-sm text-text">Education edition</span>
            <span className="block text-xs text-muted">
              Try out your world with Education edition&apos;s toolset.
            </span>
          </span>
          <Switch
            label="Education edition"
            checked={education}
            onChange={setEducation}
          />
        </div>
      </fieldset>

      <Button type="submit" disabled={saving || query.isLoading || query.isError}>
        {saving ? "Saving…" : "Save world options"}
      </Button>
    </form>
  );
}
