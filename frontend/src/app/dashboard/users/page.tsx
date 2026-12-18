"use client";

import * as React from "react";
import { api } from "@/lib/api";
import type { ClinicUser } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { FormNote } from "@/components/ui/form";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

export default function UsersPage() {
  const [users, setUsers] = React.useState<ClinicUser[]>([]);
  const [error, setError] = React.useState("");
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(() => {
    setLoading(true);
    setError("");
    api
      .listUsers()
      .then(setUsers)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Users</h1>
        <p className="text-muted-foreground">
          Owners only. Everyone who can sign in to this clinic.
        </p>
      </div>
      <FormNote>
        New accounts are created by the clinic operator — there is no
        self-registration, so nobody can sign themselves up to a clinic.
      </FormNote>
      {loading ? (
        <LoadingState label="Loading users…" />
      ) : error ? (
        <ErrorState
          title="Could not load users"
          description={error}
          onRetry={load}
        />
      ) : users.length === 0 ? (
        <EmptyState
          title="No users found"
          description="The operator creates accounts for this clinic."
        />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Email</TableHead>
              <TableHead>Role</TableHead>
              <TableHead>Status</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {users.map((u) => (
              <TableRow key={u.id}>
                <TableCell className="font-medium">{u.email}</TableCell>
                <TableCell className="capitalize">{u.role}</TableCell>
                <TableCell>
                  <Badge variant={u.is_active ? "success" : "destructive"}>
                    {u.is_active ? "Active" : "Deactivated"}
                  </Badge>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  );
}
