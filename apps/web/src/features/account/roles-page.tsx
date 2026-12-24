import { CheckIcon, MinusIcon } from "lucide-react";
import { Fragment } from "react";

import { ApiError } from "@/api/client";
import { usePermissions, useSession } from "@/api/queries";
import { ROLES, type Permission } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { cn } from "@/lib/utils";

export function RolesPage() {
  const { data, error, refetch } = usePermissions();
  const mine = useSession().data?.role;
  if (!data) {
    if (error instanceof ApiError && error.code === "unsupported") {
      return <EmptyState title="No roles here">{error.message}</EmptyState>;
    }
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading what each role can do" />;
  }
  const areas = [...new Set(data.map(({ area }) => area))];
  return (
    <div className="grid gap-3">
      <div className="overflow-x-auto rounded-lg border bg-card">
        <table className="w-full border-collapse">
          <caption className="sr-only">What each role can do</caption>
          <thead>
            <tr className="border-b">
              <th scope="col" className="p-3 text-left font-medium">
                Can
              </th>
              {ROLES.map((role) => (
                <th
                  key={role}
                  scope="col"
                  className={cn(
                    "w-16 p-3 text-center font-medium sm:w-24",
                    role === mine && "bg-secondary",
                  )}
                >
                  {role}
                  {role === mine && (
                    <span className="block text-xs font-normal text-muted-foreground">you</span>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {areas.map((area) => (
              <Fragment key={area}>
                <tr className="border-b">
                  <th
                    scope="colgroup"
                    colSpan={ROLES.length + 1}
                    className="bg-muted px-3 py-1.5 text-left text-xs font-medium text-muted-foreground"
                  >
                    {area}
                  </th>
                </tr>
                {data
                  .filter((one) => one.area === area)
                  .map((one) => (
                    <PermissionRow key={one.key} permission={one} mine={mine} />
                  ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-muted-foreground">
        * Also asks for the password again when the sign-in is more than a few minutes old. Scripts
        that use the API token count as a trader and can do none of these.
      </p>
    </div>
  );
}

function PermissionRow({
  permission,
  mine,
}: {
  permission: Permission;
  mine: string | null | undefined;
}) {
  return (
    <tr className="border-b last:border-b-0">
      <th scope="row" className="p-3 text-left font-normal">
        {permission.label}
        {permission.recent_login && " *"}
      </th>
      {ROLES.map((role) => {
        const may = permission.roles.includes(role);
        const Icon = may ? CheckIcon : MinusIcon;
        return (
          <td key={role} className={cn("p-3 text-center", role === mine && "bg-secondary")}>
            <Icon
              aria-hidden
              className={cn("mx-auto size-4", may ? "text-primary" : "text-muted-foreground")}
            />
            <span className="sr-only">{may ? "yes" : "no"}</span>
          </td>
        );
      })}
    </tr>
  );
}
