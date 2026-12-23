import { useSession } from "@/api/queries";
import { cn } from "@/lib/utils";

/** The role decides which buttons work, so the person can see which one they have. */
export function SignedInAs({ className }: { className?: string }) {
  const session = useSession().data;
  if (!session?.role) return null;
  const { name, role, required } = session;
  const who = name ?? (required && role === "admin" ? "Owner" : null);
  return (
    <p className={cn("text-xs text-muted-foreground", className)}>
      <span className="sr-only">Signed in as </span>
      {who ? `${who}, ${role}` : role}
    </p>
  );
}
