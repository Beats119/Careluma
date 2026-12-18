"use client";

import * as React from "react";
import { api, formatWhen, maskPhone } from "@/lib/api";
import type { CallLog, ClinicSettings } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

function transcriptLines(log: CallLog): string[] {
  if (!Array.isArray(log.transcript)) return [];
  return log.transcript.map((turn) => {
    if (typeof turn === "string") return turn;
    if (turn && typeof turn === "object") {
      const speaker =
        (turn as { speaker?: string; role?: string }).speaker ??
        (turn as { role?: string }).role ??
        "—";
      const text = (turn as { text?: string }).text ?? "";
      return `${speaker}: ${text}`;
    }
    return String(turn);
  });
}

export default function CallsPage() {
  const [calls, setCalls] = React.useState<CallLog[]>([]);
  const [settings, setSettings] = React.useState<ClinicSettings | null>(null);
  const [error, setError] = React.useState("");
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(() => {
    setLoading(true);
    setError("");
    Promise.all([api.listCalls(), api.getSettings()])
      .then(([c, s]) => {
        setCalls(c);
        setSettings(s);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Call logs</h1>
        <p className="text-muted-foreground">
          Every patient call the receptionist handled, with its transcript
          and outcome.
        </p>
      </div>
      {loading ? (
        <LoadingState label="Loading call logs…" />
      ) : error ? (
        <ErrorState
          title="Could not load call logs"
          description={error}
          onRetry={load}
        />
      ) : calls.length === 0 ? (
        <EmptyState
          title="No calls logged yet"
          description="When a patient calls, the transcript and outcome appear here."
        />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>When</TableHead>
              <TableHead>Caller</TableHead>
              <TableHead>Outcome</TableHead>
              <TableHead>Transcript</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {calls.map((c) => (
              <TableRow key={c.id}>
                <TableCell className="whitespace-nowrap">
                  {formatWhen(c.created_at, settings?.timezone)}
                </TableCell>
                <TableCell>{maskPhone(c.caller_phone)}</TableCell>
                <TableCell>
                  <Badge variant="secondary">{c.outcome || "—"}</Badge>
                </TableCell>
                <TableCell className="min-w-64">
                  <details>
                    <summary className="cursor-pointer text-primary">
                      View transcript
                    </summary>
                    <ul className="mt-2 space-y-1 text-sm text-muted-foreground">
                      {transcriptLines(c).map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                      {transcriptLines(c).length === 0 ? (
                        <li>No transcript recorded for this call.</li>
                      ) : null}
                    </ul>
                  </details>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  );
}
