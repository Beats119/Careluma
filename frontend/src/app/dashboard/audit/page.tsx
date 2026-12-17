"use client";

import * as React from "react";
import { api } from "@/lib/api";
import type { AuditEntry } from "@/lib/types";
import { FormError } from "@/components/ui/form";
import { EmptyState, LoadingState } from "@/components/ui/states";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

export default function AuditPage() {
  const [entries, setEntries] = React.useState<AuditEntry[]>([]);
  const [error, setError] = React.useState("");
  const [loading, setLoading] = React.useState(true);

  React.useEffect(() => {
    api
      .listAudit()
      .then(setEntries)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Audit log</h1>
        <p className="text-muted-foreground">
          Owners only. Every booking change and login, append-only — rows
          can never be edited or deleted.
        </p>
      </div>
      <FormError>{error}</FormError>
      {loading ? (
        <LoadingState label="Loading audit log…" />
      ) : entries.length === 0 ? (
        <EmptyState
          title="No audit entries yet"
          description="Booking and login events appear here as they happen."
        />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>When</TableHead>
              <TableHead>Actor</TableHead>
              <TableHead>Action</TableHead>
              <TableHead>Details</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {entries.map((e) => (
              <TableRow key={e.id}>
                <TableCell className="whitespace-nowrap">
                  {new Date(e.created_at).toLocaleString("en-IN")}
                </TableCell>
                <TableCell>{e.actor}</TableCell>
                <TableCell className="font-medium">{e.action}</TableCell>
                <TableCell className="text-muted-foreground">
                  {[e.entity_type, e.entity_id].filter(Boolean).join(" ")}
                  {e.details && Object.keys(e.details).length > 0
                    ? ` — ${JSON.stringify(e.details)}`
                    : ""}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  );
}
