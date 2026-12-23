import { useRef, useState } from "react";

import { useApi } from "@/api/context";
import { useSession, useUsers } from "@/api/queries";
import type { User } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";

import { ActionResult } from "./action-result";
import { useAdminAction } from "./use-admin-action";
import { UserDialog } from "./user-dialog";

export function UsersSection() {
  const { data: users, error, refetch } = useUsers();
  const [done, setDone] = useState("");
  const session = useSession().data;
  const section = useRef<HTMLElement>(null);
  return (
    <section
      ref={section}
      tabIndex={-1}
      aria-label="Users"
      className="border-b outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset @3xl:overflow-y-auto @3xl:border-b-0"
    >
      <div className="flex min-h-9 items-center justify-between gap-2 border-b px-3 py-1">
        <h3 className="font-medium">Users</h3>
        {users && <UserDialog user={null} first={!users.length} onDone={setDone} />}
      </div>
      <p role="status" className={done ? "border-b px-3 py-1.5" : "sr-only"}>
        {done}
      </p>
      {!users && error && <ErrorState error={error} onRetry={() => void refetch()} />}
      {!users && !error && <LoadingState label="Loading users" rows={3} />}
      {users?.length === 0 && (
        <EmptyState title="No users yet">
          {session?.required
            ? "Only the owner can sign in, with the password from the backend's settings."
            : "Nobody has to sign in yet. Once there is a user, everyone does."}{" "}
          The first user must be an admin.
        </EmptyState>
      )}
      {users && users.length > 0 && (
        <table className="data-table">
          <caption className="sr-only">People who may sign in</caption>
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col">Role</th>
              <th scope="col" className="hidden @md:table-cell">
                Added
              </th>
              <th scope="col">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {users.map((user) => (
              <tr key={user.name}>
                <th scope="row" className="font-medium break-all whitespace-normal!">
                  {user.name}
                  {user.name === session?.name && " (you)"}
                </th>
                <td>{user.role}</td>
                <td className="hidden @md:table-cell">{formatDate(user.created_at)}</td>
                <td>
                  <div className="flex justify-end gap-1">
                    <UserDialog user={user} onDone={setDone} />
                    <RemoveUser
                      user={user}
                      isSelf={user.name === session?.name}
                      onRemoved={() => {
                        setDone(`${user.name} was removed and signed out.`);
                        // Its button goes away, and the keyboard must not be left nowhere.
                        section.current?.focus();
                      }}
                    />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

interface RemoveProps {
  user: User;
  isSelf: boolean;
  onRemoved: () => void;
}

function RemoveUser({ user, isSelf, onRemoved }: RemoveProps) {
  const api = useApi();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const removed = useRef(false);
  const remove = async () => {
    if (!(await action.run(() => api.removeUser(user.name)))) return;
    removed.current = true;
    setOpen(false);
  };
  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (action.busy) return;
        action.clear();
        setOpen(next);
      }}
    >
      <AlertDialogTrigger asChild>
        <Button size="xs" variant="outline" aria-label={`Remove ${user.name}`}>
          Remove
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent
        onCloseAutoFocus={(event) => {
          if (!removed.current) return;
          event.preventDefault();
          onRemoved();
        }}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>Remove {user.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            {isSelf
              ? "This is you. You will be signed out at once and can't sign in with this name again."
              : "They are signed out at once and can't sign in again. What they did stays in the audit log."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <ActionResult action={action} button={button} />
        <AlertDialogFooter>
          <AlertDialogCancel disabled={action.busy}>Go back</AlertDialogCancel>
          {/* A plain button: the dialog must stay open until the backend has answered. */}
          <Button
            ref={button}
            disabled={action.busy}
            className="bg-destructive text-background hover:bg-destructive/90"
            onClick={() => void remove()}
          >
            {action.busy ? "Removing" : "Remove user"}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
