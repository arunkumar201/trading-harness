import { type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { type Role, ROLES, type User, type UserChange } from "@/api/types";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import { USER_NAME, USER_NAME_HELP } from "@/features/auth/gates";
import { isLongEnough, MIN_PASSWORD } from "@/features/auth/password-form";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";

// Without the ones that look alike, since it may be read out over the phone.
const LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"; // pragma: allowlist secret

/** 16 characters, which is about 79 random bits. */
function randomPassword(): string {
  const picked: string[] = [];
  while (picked.length < 16) {
    // A byte past the last full round would make the first letters likelier.
    for (const byte of crypto.getRandomValues(new Uint8Array(32))) {
      const letter = byte < 248 ? LETTERS[byte % 31] : undefined;
      if (letter && picked.length < 16) picked.push(letter);
    }
  }
  return [0, 4, 8, 12].map((start) => picked.slice(start, start + 4).join("")).join("-");
}
const E_MAIL = /^[a-z0-9._%+'-]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+$/;
type Field = "name" | "password" | "email";
const ROLE_HELP: Record<Role, string> = {
  viewer: "Looks at everything but the users, and changes nothing.",
  trader: "Also places and cancels paper orders, stops trading, and uses the chat and backtests.",
  admin: "Also changes limits, allows trading again and manages users.",
};

interface Props {
  /** Null to add one. */
  user: User | null;
  /** This is the person at the screen. */
  isSelf?: boolean;
  /** Nobody else is there yet, so it has to be an admin. */
  first?: boolean;
  onDone: (words: string) => void;
}

export function UserDialog({ user, isSelf = false, first = false, onDone }: Props) {
  const action = useAdminAction();
  const [open, setOpen] = useState(false);
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (action.busy) return;
        action.clear();
        setOpen(next);
      }}
    >
      <DialogTrigger asChild>
        <Button size="xs" variant="outline" aria-label={user ? `Change ${user.name}` : undefined}>
          {user ? "Change" : "Add user"}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{user ? `Change ${user.name}` : "Add a user"}</DialogTitle>
          <DialogDescription>
            {user
              ? "A new role counts from their next click. A new password signs them out everywhere and disconnects their brokers."
              : "Give them the password yourself. It is temporary: they choose their own at the first sign-in, within 7 days."}
          </DialogDescription>
        </DialogHeader>
        <UserForm
          user={user}
          isSelf={isSelf}
          startRole={user?.role ?? (first ? "admin" : "viewer")}
          action={action}
          onDone={(words) => {
            setOpen(false);
            onDone(words);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

interface FormProps {
  user: User | null;
  isSelf: boolean;
  startRole: Role;
  action: ReturnType<typeof useAdminAction>;
  onDone: (words: string) => void;
}

function UserForm({ user, isSelf, startRole, action, onDone }: FormProps) {
  const api = useApi();
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const nameField = useRef<HTMLInputElement>(null);
  // The password stays in its field and out of React state, so it goes away with the dialog.
  const passwordField = useRef<HTMLInputElement>(null);
  const emailField = useRef<HTMLInputElement>(null);
  const [role, setRole] = useState<Role>(startRole);
  const [copied, setCopied] = useState("");
  // They have to pass a made-up one on, so they have to see it.
  const [shown, setShown] = useState(false);
  const [problem, setProblem] = useState<{ field: Field; text: string } | null>(null);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = user?.name ?? nameField.current?.value.trim().toLowerCase() ?? "";
    const password = passwordField.current?.value ?? "";
    if (!user && !USER_NAME.test(name)) {
      setProblem({
        field: "name",
        text: USER_NAME_HELP,
      });
      return nameField.current?.focus();
    }
    // By character, as the backend counts.
    if ((!user || password) && !isLongEnough(password)) {
      setProblem({ field: "password", text: `Use at least ${MIN_PASSWORD} characters.` });
      return passwordField.current?.focus();
    }
    const email = emailField.current?.value.trim().toLowerCase() || null;
    if (email && !E_MAIL.test(email)) {
      setProblem({ field: "email", text: "Enter an address such as asha@example.com." });
      return emailField.current?.focus();
    }
    setProblem(null);
    const change: UserChange = {
      ...(email === (user?.email ?? null) ? {} : { email }),
      ...(role === user?.role ? {} : { role }),
      ...(password ? { password } : {}),
    };
    if (user && !Object.keys(change).length) return onDone(`Nothing was changed for ${name}.`);
    const made = await action.run(() =>
      user ? api.changeUser(name, change) : api.addUser({ name, role, password, email }),
    );
    if (made) onDone(user ? `${name} was changed.` : `${name} was added as ${role}.`);
  };

  const problemIn = (field: Field) =>
    problem?.field === field && (
      <p id={`${id}-${field}-error`} role="alert" className="text-destructive">
        {problem.text}
      </p>
    );
  const invalid = (field: Field) =>
    problem?.field === field
      ? { "aria-invalid": true, "aria-describedby": `${id}-${field}-error` }
      : {};

  return (
    <>
      <form
        noValidate
        autoComplete="off"
        aria-label={user ? `Change ${user.name}` : "Add a user"}
        aria-busy={action.busy}
        onSubmit={(event) => void submit(event)}
        className="grid gap-4"
      >
        {!user && (
          <div className="grid gap-2">
            <Label htmlFor={`${id}-name`}>Name</Label>
            <Input
              ref={nameField}
              id={`${id}-name`}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={32}
              readOnly={action.busy}
              {...invalid("name")}
            />
            {problemIn("name")}
          </div>
        )}
        <div className="grid gap-2">
          <Label htmlFor={`${id}-role`}>Role</Label>
          <Select
            value={role}
            disabled={action.busy}
            onValueChange={(picked) => setRole(picked as Role)}
          >
            <SelectTrigger id={`${id}-role`} aria-describedby={`${id}-role-help`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper">
              {ROLES.map((name) => (
                <SelectItem key={name} value={name}>
                  {name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p id={`${id}-role-help`} className="text-muted-foreground">
            {ROLE_HELP[role]}
          </p>
        </div>
        <div className="grid gap-2">
          <Label htmlFor={`${id}-email`}>E-mail address (optional)</Label>
          <Input
            ref={emailField}
            id={`${id}-email`}
            type="email"
            autoComplete="off"
            maxLength={254}
            defaultValue={user?.email ?? ""}
            readOnly={action.busy}
            {...invalid("email")}
          />
          {problemIn("email")}
          <p className="text-muted-foreground">
            Whoever reads its mail can choose a new password for this account, so check it.
          </p>
        </div>
        {isSelf ? (
          <p className="text-muted-foreground">
            This is you. Change your own password under Account, Password and sign-in.
          </p>
        ) : (
          <div className="grid gap-2">
            <Label htmlFor={`${id}-password`}>
              {user ? "New password (empty keeps the old one)" : "Password"}
            </Label>
            <div className="flex gap-2">
              <Input
                ref={passwordField}
                id={`${id}-password`}
                type={shown ? "text" : "password"}
                autoComplete="new-password"
                spellCheck={false}
                maxLength={1024}
                readOnly={action.busy}
                {...invalid("password")}
              />
              <Button
                type="button"
                variant="outline"
                disabled={action.busy}
                onClick={() => {
                  const field = passwordField.current;
                  if (!field) return;
                  field.value = randomPassword();
                  setShown(true);
                  navigator.clipboard?.writeText(field.value).then(
                    () => setCopied("Copied. Send it to them now: it isn’t shown again."),
                    () => setCopied("Write it down now: it isn’t shown again."),
                  );
                }}
              >
                Generate
              </Button>
            </div>
            {problemIn("password")}
            <p role="status" className={copied ? "text-muted-foreground" : "sr-only"}>
              {copied}
            </p>
          </div>
        )}
        <DialogFooter>
          <Button ref={button} type="submit" disabled={action.busy}>
            {action.busy ? "Saving" : user ? "Save" : "Add user"}
          </Button>
        </DialogFooter>
      </form>
      <ActionResult action={action} button={button} />
    </>
  );
}
