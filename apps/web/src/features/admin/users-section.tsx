import { EllipsisVerticalIcon, SearchIcon } from "lucide-react";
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
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { UserDialog } from "./user-dialog";
import { USER_STEPS, type StepName } from "./user-steps";

const MANY = 4;

interface Props {
  title?: string;
  heading?: "h2" | "h3";
}

export function UsersSection({ title = "Users", heading: Heading = "h3" }: Props) {
  const { data: users, error, refetch } = useUsers();
  const [done, setDone] = useState("");
  const [find, setFind] = useState("");
  const [asked, setAsked] = useState<{ user: User; step: StepName } | null>(null);
  const session = useSession().data;
  const section = useRef<HTMLElement>(null);
  // What was pressed, to give the keyboard back to after a question.
  const opener = useRef<HTMLElement | null>(null);
  const shown = users?.filter(({ name }) => name.includes(find.trim().toLowerCase()));
  const ask = (user: User, step: StepName, from: HTMLElement | null) => {
    opener.current = from;
    setAsked({ user, step });
  };
  return (
    <section
      ref={section}
      tabIndex={-1}
      aria-label="Users"
      className="@container border-b border-border outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset @3xl:overflow-y-auto @3xl:border-b-0"
    >
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2">
        <div className="flex items-center gap-2">
          <Heading className="text-sm font-semibold text-foreground">{title}</Heading>
          {users && users.length > 0 && (
            <Badge variant="outline" className="tabular-nums">
              {users.length}
            </Badge>
          )}
        </div>
        <div className="flex items-center gap-2">
          {users && users.length > MANY && (
            <div className="relative">
              <SearchIcon
                aria-hidden
                className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground"
              />
              <Input
                type="search"
                aria-label="Find a user"
                placeholder="Find a user"
                value={find}
                onChange={(event) => setFind(event.target.value)}
                className="h-7 max-w-44 pl-7 text-xs"
              />
            </div>
          )}
          {users && <UserDialog user={null} first={!users.length} onDone={setDone} />}
        </div>
      </div>
      <p
        role="status"
        className={
          done
            ? "border-b border-border bg-info-fill px-4 py-2 text-xs font-medium text-info"
            : "sr-only"
        }
      >
        {done}
      </p>
      {!users && error && <ErrorState error={error} onRetry={() => void refetch()} />}
      {!users && !error && <LoadingState label="Loading users" variant="table" rows={3} />}
      {users?.length === 0 && (
        <EmptyState title="No users yet">
          {session?.required
            ? "Only the owner can sign in, with the password from the server's settings."
            : "Nobody has to sign in yet. Once there is a user, everyone does."}{" "}
          The first user must be an admin.
        </EmptyState>
      )}
      {shown && users && users.length > 0 && (
        <div className="overflow-x-auto">
          <table className="data-table">
            <caption className="sr-only">People who may sign in</caption>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Role</th>
                <th scope="col" className="hidden @2xl:table-cell">
                  Two-step
                </th>
                <th scope="col" className="hidden @xl:table-cell">
                  Last sign-in
                </th>
                <th scope="col" className="hidden @3xl:table-cell">
                  Added
                </th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((user) => (
                <UserRow
                  key={user.name}
                  user={user}
                  isSelf={user.name === session?.name}
                  onDone={setDone}
                  onAsk={(step, from) => ask(user, step, from)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {shown?.length === 0 && users && users.length > 0 && (
        <p className="p-4 text-xs text-muted-foreground">Nobody has a name like that.</p>
      )}
      {asked && (
        <Question
          {...asked}
          isSelf={asked.user.name === session?.name}
          onClose={(words) => {
            setAsked(null);
            if (words) setDone(words);
          }}
          onFocusBack={() => {
            // After a removal its button is gone, and the keyboard must not be left nowhere.
            if (opener.current?.isConnected) opener.current.focus();
            else section.current?.focus();
          }}
        />
      )}
    </section>
  );
}

interface RowProps {
  user: User;
  isSelf: boolean;
  onDone: (words: string) => void;
  onAsk: (step: StepName, from: HTMLElement | null) => void;
}

function UserRow({ user, isSelf, onDone, onAsk }: RowProps) {
  const more = useRef<HTMLButtonElement>(null);
  // The menu gives the focus back to its button as it closes, which must not take it off a question.
  const picked = useRef(false);
  const steps: [StepName, string | null][] = [
    ["signOut", user.sessions ? null : "not signed in"],
    ["resetTwoStep", user.two_step ? null : "it is off"],
    [user.disabled ? "enable" : "disable", isSelf ? "this is you" : null],
    // Also here, since a narrow table has no room for the button.
    ["remove", null],
  ];
  return (
    <tr className={user.disabled ? "text-muted-foreground" : undefined}>
      <th
        scope="row"
        // The table's own style is for the head of a column.
        className={cn(
          "static! border-b py-1.5 text-sm! font-medium break-words whitespace-normal! shadow-none!",
          !user.disabled && "text-foreground!",
        )}
      >
        {user.name}
        {isSelf && " (you)"}{" "}
        {user.disabled && (
          <Badge variant="outline" className="ml-0.5">
            Turned off
          </Badge>
        )}
        {user.must_change_password && !user.disabled && (
          <Badge variant="warning" className="ml-0.5">
            Temporary password
          </Badge>
        )}
        {user.email && (
          <span className="block text-xs font-normal break-all text-muted-foreground">
            {user.email}
          </span>
        )}
      </th>
      <td className="capitalize">{user.role}</td>
      <td className="hidden @2xl:table-cell">{user.two_step ? "On" : "Off"}</td>
      <td className="hidden tabular-nums @xl:table-cell">
        {user.last_login_at ? formatDateTime(user.last_login_at) : "Never"}
      </td>
      <td className="hidden tabular-nums @3xl:table-cell">{formatDate(user.created_at)}</td>
      <td>
        <div className="flex justify-end gap-1">
          <UserDialog user={user} isSelf={isSelf} onDone={onDone} />
          <Button
            size="xs"
            variant="outline"
            aria-label={`Remove ${user.name}`}
            className="hidden @lg:inline-flex"
            onClick={(event) => onAsk("remove", event.currentTarget)}
          >
            Remove
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                ref={more}
                size="icon-xs"
                variant="ghost"
                aria-label={`More for ${user.name}`}
              >
                <EllipsisVerticalIcon aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent
              align="end"
              onCloseAutoFocus={(event) => {
                if (picked.current) event.preventDefault();
                picked.current = false;
              }}
            >
              {steps.map(([step, why]) => (
                <DropdownMenuItem
                  key={step}
                  disabled={why !== null}
                  onSelect={() => {
                    picked.current = true;
                    onAsk(step, more.current);
                  }}
                >
                  {USER_STEPS[step].menu}
                  {why && ` (${why})`}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </td>
    </tr>
  );
}

interface QuestionProps {
  user: User;
  step: StepName;
  isSelf: boolean;
  /** With words when it was done. */
  onClose: (words?: string) => void;
  onFocusBack: () => void;
}

/** Asks first: each of these ends what someone is doing. */
function Question({ user, step, isSelf, onClose, onFocusBack }: QuestionProps) {
  const api = useApi();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const { title, about, press, busy, done, run, safe } = USER_STEPS[step];
  return (
    <AlertDialog
      open
      onOpenChange={() => {
        if (!action.busy) onClose();
      }}
    >
      <AlertDialogContent
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          onFocusBack();
        }}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>{title(user.name)}</AlertDialogTitle>
          <AlertDialogDescription>{about(isSelf)}</AlertDialogDescription>
        </AlertDialogHeader>
        <ActionResult action={action} button={button} />
        <AlertDialogFooter>
          <AlertDialogCancel disabled={action.busy}>Go back</AlertDialogCancel>
          {/* A plain button: the dialog must stay open until the backend has answered. */}
          <Button
            ref={button}
            disabled={action.busy}
            variant={safe ? "default" : "destructive"}
            onClick={async () => {
              if (await action.run(() => run(api, user.name))) onClose(done(user.name));
            }}
          >
            {action.busy ? busy : press}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
