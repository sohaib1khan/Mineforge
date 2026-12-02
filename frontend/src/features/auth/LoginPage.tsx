import { useEffect, useId, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { APP_DISPLAY_NAME, AUTHOR_NAME, AUTHOR_URL } from "../../app/constants";
import { Icon, Icons } from "../../components/icons";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { ApiError } from "../../lib/api";
import { LobbyMonitor } from "./LobbyMonitor";
import { useAuth } from "./AuthContext";

const HIGHLIGHTS = [
  {
    icon: Icons.Worlds,
    title: "Switch worlds safely",
    detail:
      "Back up the live world, flip to another map, and keep everyone’s progress.",
  },
  {
    icon: Icons.Addons,
    title: "Add-ons & packs",
    detail: "Install behavior and resource packs, then turn them on per world.",
  },
  {
    icon: Icons.Backups,
    title: "Backups on tap",
    detail:
      "Snapshot the active world from your phone or laptop, then restore if needed.",
  },
  {
    icon: Icons.Server,
    title: "Server controls",
    detail: "Start or stop Bedrock, edit allowlist and cheats, watch the live console.",
  },
] as const;

export function LoginPage() {
  const { login, user, needsSetup, isLoading } = useAuth();
  const navigate = useNavigate();
  const panelId = useId();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [gateOpen, setGateOpen] = useState(false);
  const isAdmin = user?.role === "admin";

  useEffect(() => {
    if (window.location.hash === "#enter") {
      setGateOpen(true);
    }
  }, []);

  useEffect(() => {
    if (!gateOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setGateOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [gateOpen]);

  if (!isLoading && needsSetup) {
    return <Navigate to="/setup" replace />;
  }
  if (!isLoading && user && !isAdmin) {
    return <Navigate to="/" replace />;
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setPending(true);
    try {
      await login(username, password);
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setPending(false);
    }
  }

  function openGate() {
    setGateOpen(true);
    if (window.location.hash !== "#enter") {
      window.history.replaceState(null, "", "#enter");
    }
  }

  function closeGate() {
    setGateOpen(false);
    if (window.location.hash === "#enter") {
      window.history.replaceState(null, "", window.location.pathname);
    }
  }

  return (
    <div className="relative -mx-4 -my-6 overflow-hidden px-4 py-6 md:-mx-0 md:px-0">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-x-0 top-0 h-[28rem] bg-[radial-gradient(ellipse_at_20%_0%,color-mix(in_srgb,var(--color-primary)_28%,transparent),transparent_55%),radial-gradient(ellipse_at_90%_10%,color-mix(in_srgb,var(--color-accent)_18%,transparent),transparent_45%)]"
      />

      <div className="relative mx-auto flex max-w-5xl items-start justify-between gap-3">
        <div className="min-w-0 space-y-3 animate-fade-in">
          <p className="font-pixel text-4xl leading-none tracking-wide text-primary mf-title-glow md:text-5xl">
            {APP_DISPLAY_NAME}
          </p>
          <h1 className="max-w-xl text-2xl font-medium leading-snug text-text md:text-3xl">
            The control panel for our Minecraft Bedrock server.
          </h1>
          <p className="max-w-lg text-sm leading-relaxed text-muted md:text-base">
            Catch the lobby screen, then head in if you already have an invite. This is
            a private panel, not a public game launcher.
          </p>
        </div>

        {!isAdmin ? (
          <button
            type="button"
            onClick={openGate}
            aria-expanded={gateOpen}
            aria-controls={panelId}
            className="group mt-1 inline-flex shrink-0 items-center gap-2 rounded-md border border-border/80 bg-surface/60 px-2.5 py-2 text-xs text-muted transition-colors hover:border-primary/50 hover:text-primary"
            title="Members entrance"
          >
            <Icon
              icon={Icons.Account}
              size={14}
              className="opacity-80 group-hover:opacity-100"
            />
            <span className="hidden font-pixel tracking-wide sm:inline">Members</span>
          </button>
        ) : (
          <Button
            variant="secondary"
            className="shrink-0 gap-2"
            onClick={() => navigate("/")}
          >
            <Icon icon={Icons.Layout} size={14} />
            Dashboard
          </Button>
        )}
      </div>

      <section className="relative mx-auto mt-8 max-w-5xl space-y-8 animate-slide-up">
        <LobbyMonitor isAdmin={Boolean(isAdmin)} />

        {isAdmin ? (
          <div className="space-y-2 border-t border-border/70 pt-4 text-sm text-muted">
            <p>
              You’re signed in. Use the TV settings above for the lobby monitor, or open
              the dashboard.
            </p>
          </div>
        ) : null}
      </section>

      <section className="relative mx-auto mt-14 max-w-5xl space-y-6 border-t border-border/70 pt-10">
        <div className="max-w-2xl space-y-2">
          <h2 className="font-pixel text-lg text-text">What you can do here</h2>
          <p className="text-sm leading-relaxed text-muted">
            Once you’re in, Home shows live server status. Admins get the full toolkit;
            everyone else can still follow worlds, backups, and the stream when it’s on.
          </p>
        </div>
        <ul className="stagger-children grid gap-6 sm:grid-cols-2">
          {HIGHLIGHTS.map((item) => (
            <li key={item.title} className="flex gap-3">
              <span className="mt-0.5 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-border bg-surface/80 text-primary">
                <Icon icon={item.icon} size={18} />
              </span>
              <span>
                <span className="block text-sm font-medium text-text">
                  {item.title}
                </span>
                <span className="mt-1 block text-sm leading-relaxed text-muted">
                  {item.detail}
                </span>
              </span>
            </li>
          ))}
        </ul>
      </section>

      <section className="relative mx-auto mt-12 max-w-5xl space-y-4 border-t border-border/70 pt-10 pb-16 md:pb-10">
        <h2 className="font-pixel text-lg text-text">Quick tour</h2>
        <ol className="grid gap-4 text-sm text-muted md:grid-cols-3">
          <li className="space-y-1">
            <span className="font-pixel text-xs text-primary">01</span>
            <p className="font-medium text-text">Watch the lobby TV</p>
            <p>Trailers and event clips play here for everyone — no account needed.</p>
          </li>
          <li className="space-y-1">
            <span className="font-pixel text-xs text-primary">02</span>
            <p className="font-medium text-text">Members entrance</p>
            <p>
              Invited? Tap the key /{" "}
              <button
                type="button"
                className="underline decoration-border hover:text-text"
                onClick={openGate}
              >
                Members
              </button>{" "}
              control (or open{" "}
              <button
                type="button"
                className="underline decoration-border hover:text-text"
                onClick={openGate}
              >
                #enter
              </button>
              ).
            </p>
          </li>
          <li className="space-y-1">
            <span className="font-pixel text-xs text-primary">03</span>
            <p className="font-medium text-text">Open Help anytime</p>
            <p>
              Short guides cover joining from a phone, add-ons, and backups.{" "}
              {isAdmin ? (
                <Link
                  to="/help"
                  className="underline decoration-border hover:text-text"
                >
                  Open Help
                </Link>
              ) : null}
            </p>
          </li>
        </ol>
        <p className="pt-4 text-xs text-muted">
          Built by{" "}
          <a
            href={AUTHOR_URL}
            className="underline decoration-border underline-offset-2 hover:text-text"
            target="_blank"
            rel="noreferrer"
          >
            {AUTHOR_NAME}
          </a>
          . Not affiliated with Mojang or Microsoft.
        </p>
      </section>

      {!isAdmin && gateOpen ? (
        <div className="fixed inset-0 z-50" role="presentation">
          <button
            type="button"
            className="absolute inset-0 bg-black/50 animate-fade-in"
            aria-label="Close sign in"
            onClick={closeGate}
          />
          <div
            id={panelId}
            role="dialog"
            aria-modal="true"
            aria-label="Members sign in"
            className="mf-sheet absolute inset-x-0 bottom-0 max-h-[85vh] overflow-y-auto rounded-t-2xl border border-border bg-surface p-5 shadow-lg animate-slide-up md:inset-auto md:bottom-6 md:right-6 md:w-[22rem] md:rounded-md"
          >
            <div className="mb-4 flex items-start justify-between gap-3">
              <div className="space-y-1">
                <p className="inline-flex items-center gap-2 font-pixel text-sm text-primary">
                  <Icon icon={Icons.Account} size={14} />
                  Members
                </p>
                <h2 className="text-lg text-text">Sign in</h2>
                <p className="text-xs text-muted">
                  Invite only. Wrong guesses can temporarily lock the account — don’t
                  share this door.
                </p>
              </div>
              <Button variant="ghost" aria-label="Close" onClick={closeGate}>
                <Icon icon={Icons.Close} size={16} />
              </Button>
            </div>
            <form className="space-y-4" onSubmit={onSubmit}>
              <Input
                label="Username"
                name="username"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                autoFocus
              />
              <Input
                label="Password"
                name="password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
              {error ? (
                <p className="text-sm text-danger" role="alert">
                  {error}
                </p>
              ) : null}
              <Button type="submit" className="w-full" disabled={pending}>
                {pending ? "Signing in…" : "Sign in"}
              </Button>
            </form>
          </div>
        </div>
      ) : null}
    </div>
  );
}
