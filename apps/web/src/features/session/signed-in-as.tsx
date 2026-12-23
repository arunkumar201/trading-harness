import { useSession } from "@/api/queries";

/** Who has signed in here and what they may do. Empty where no sign-in is needed. */
export function SignedInAs({ className }: { className?: string }) {
  const { data } = useSession();
  if (!data?.required || !data.role) return null;
  // Only the owner and scripts have no name, and only the owner of the two is an admin.
  const who = data.name ?? (data.role === "admin" ? "Owner" : "Access token");
  return (
    <p className={className} title={`Signed in as ${who}, ${data.role}`}>
      <span className="sr-only">Signed in as </span>
      {who}, {data.role}
    </p>
  );
}
