import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";

import { APP_DISPLAY_NAME, AUTHOR_NAME, AUTHOR_URL } from "../../app/constants";
import { Icon, Icons } from "../../components/icons";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { ApiError } from "../../lib/api";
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
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  if (!isLoading && needsSetup) {
    return <Navigate to="/setup" replace />;
  }
  if (!isLoading && user) {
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

  return (
    <div className="relative -mx-4 -my-6 overflow-hidden px-4 py-6 md:-mx-0 md:px-0">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-x-0 top-0 h-[28rem] bg-[radial-gradient(ellipse_at_20%_0%,color-mix(in_srgb,var(--color-primary)_28%,transparent),transparent_55%),radial-gradient(ellipse_at_90%_10%,color-mix(in_srgb,var(--color-accent)_18%,transparent),transparent_45%)]"
      />

      <section className="relative mx-auto grid max-w-5xl gap-10 lg:grid-cols-[1.15fr_0.85fr] lg:items-center lg:gap-14">
        <div className="space-y-8 animate-fade-in">
          <div className="space-y-4">
            <p className="font-pixel text-4xl leading-none tracking-wide text-primary mf-title-glow md:text-5xl">
              {APP_DISPLAY_NAME}
            </p>
            <h1 className="max-w-xl text-2xl font-medium leading-snug text-text md:text-3xl">
              The control panel for our Minecraft Bedrock server.
            </h1>
            <p className="max-w-lg text-sm leading-relaxed text-muted md:text-base">
              Friends with an account can check who’s online, switch maps, manage packs,
              and help keep the world safe — from a browser on phone or desktop. This is
              a private panel, not a public game launcher.
            </p>
          </div>

          <PanelPreview />
        </div>

        <div className="relative space-y-5 animate-slide-up lg:justify-self-end lg:w-full lg:max-w-md">
          <div className="space-y-2">
            <h2 className="font-pixel text-xl text-text">Sign in</h2>
            <p className="text-sm text-muted">
              Use the account you were given. There is no public registration.
            </p>
          </div>
          <form className="space-y-4" onSubmit={onSubmit}>
            <Input
              label="Username"
              name="username"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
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
          <p className="text-xs text-muted">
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
        </div>
      </section>

      <section className="relative mx-auto mt-14 max-w-5xl space-y-6 border-t border-border/70 pt-10">
        <div className="max-w-2xl space-y-2">
          <h2 className="font-pixel text-lg text-text">What you can do here</h2>
          <p className="text-sm leading-relaxed text-muted">
            Once you sign in, the home screen shows live server status. Admins get the
            full toolkit; everyone else can still follow worlds, backups, and the stream
            when it’s on.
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

      <section className="relative mx-auto mt-12 max-w-5xl space-y-4 border-t border-border/70 pt-10 pb-4">
        <h2 className="font-pixel text-lg text-text">Quick tour</h2>
        <ol className="grid gap-4 text-sm text-muted md:grid-cols-3">
          <li className="space-y-1">
            <span className="font-pixel text-xs text-primary">01</span>
            <p className="font-medium text-text">Sign in with your invite</p>
            <p>
              Ask the host if you need a username. Accounts are created by an admin.
            </p>
          </li>
          <li className="space-y-1">
            <span className="font-pixel text-xs text-primary">02</span>
            <p className="font-medium text-text">Check Home</p>
            <p>See if Bedrock is up, who’s online, and what world is loaded.</p>
          </li>
          <li className="space-y-1">
            <span className="font-pixel text-xs text-primary">03</span>
            <p className="font-medium text-text">Open Help anytime</p>
            <p>Short guides cover joining from a phone, add-ons, and backups.</p>
          </li>
        </ol>
      </section>
    </div>
  );
}

function PanelPreview() {
  return (
    <div
      aria-hidden
      className="relative overflow-hidden rounded-md border border-border/80 bg-surface/70 shadow-[var(--shadow-soft)]"
    >
      <div className="flex items-center gap-2 border-b border-border/70 px-3 py-2">
        <span className="h-2.5 w-2.5 rounded-full bg-primary mf-status-pulse" />
        <span className="font-pixel text-[11px] tracking-wide text-muted">
          Live demo preview
        </span>
      </div>
      <div className="grid gap-3 p-3 sm:grid-cols-[0.9fr_1.1fr]">
        <div className="space-y-2 rounded border border-border/60 bg-bg/50 p-3">
          <p className="text-[11px] uppercase tracking-wide text-muted">Bedrock</p>
          <p className="font-pixel text-sm text-primary">Running</p>
          <p className="text-xs text-muted">World · Demo Plains</p>
          <p className="text-xs text-muted">Players · 2 online</p>
        </div>
        <div className="space-y-2 rounded border border-border/60 bg-bg/40 p-3">
          <p className="text-[11px] uppercase tracking-wide text-muted">Recent jobs</p>
          <div className="space-y-1.5 text-xs text-text">
            <p className="flex items-center justify-between gap-2">
              <span>World backup</span>
              <span className="text-primary">Done</span>
            </p>
            <p className="flex items-center justify-between gap-2">
              <span>Switch world</span>
              <span className="text-muted">Queued</span>
            </p>
            <p className="flex items-center justify-between gap-2">
              <span>Add-on apply</span>
              <span className="text-accent">Ready</span>
            </p>
          </div>
        </div>
      </div>
      <div className="border-t border-border/70 px-3 py-2 text-[11px] text-muted">
        Sample layout — real numbers show up after you sign in.
      </div>
    </div>
  );
}
