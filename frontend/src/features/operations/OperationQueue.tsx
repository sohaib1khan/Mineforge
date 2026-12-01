import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "../../components/ui/Button";
import { useAuth } from "../auth/AuthContext";
import { cancelOperation, fetchOperations } from "../../lib/api";
import { confirmStopJob, isOpenOperation, operationTitle } from "./operationSteps";

export function OperationQueue() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const isAdmin = user?.role === "admin";
  const query = useQuery({
    queryKey: ["operations", "open"],
    queryFn: () => fetchOperations(30),
    enabled: Boolean(user),
    refetchInterval: 4000,
  });
  const stop = useMutation({
    mutationFn: (operationId: number) => cancelOperation(operationId),
    onSuccess: async () => {
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ["operations"] });
    },
    onError: (err: Error) => setError(err.message),
  });

  const open = (query.data?.operations ?? []).filter((op) =>
    isOpenOperation(op.status),
  );
  if (!user || open.length === 0) {
    return null;
  }

  return (
    <section
      aria-label="Job queue"
      className="mb-4 rounded-lg border border-border bg-surface px-4 py-3"
    >
      <div className="flex items-center justify-between gap-3">
        <p className="font-pixel text-sm text-text">Job queue</p>
        <p className="text-xs text-muted">{open.length} active</p>
      </div>
      <ul className="mt-2 space-y-2">
        {open.map((op) => (
          <li key={op.id} className="flex items-center justify-between gap-3">
            <div className="min-w-0">
              <p className="truncate text-sm text-text">{operationTitle(op.type)}</p>
              <p className="text-xs text-muted">
                #{op.id} · {op.status === "running" ? "Running" : "Queued"}
              </p>
            </div>
            {isAdmin ? (
              <Button
                variant="danger"
                disabled={stop.isPending}
                onClick={() => {
                  if (confirmStopJob()) stop.mutate(op.id);
                }}
              >
                Stop
              </Button>
            ) : null}
          </li>
        ))}
      </ul>
      {error ? <p className="mt-2 text-xs text-danger">{error}</p> : null}
      {isAdmin ? (
        <p className="mt-2 text-xs text-muted">
          Stop clears a stuck job so the next switch, backup, or reset can run. If
          Bedrock stays stopped, start it from Server.
        </p>
      ) : null}
    </section>
  );
}
