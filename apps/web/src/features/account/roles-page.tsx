import { CheckIcon, MinusIcon } from "lucide-react";
import { Fragment } from "react";

import { ApiError } from "@/api/client";
import { usePermissions, useSession } from "@/api/queries";
import { ROLES, type Permission } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";

export function RolesPage() {
  const { data, error, refetch } = usePermissions();
  const mine = useSession().data?.role;
  if (!data) {
    if (error instanceof ApiError && error.code === "unsupported") {
      return <EmptyState title="No roles here">{error.message}</EmptyState>;
    }
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading what each role can do" variant="table" />;
  }
  const areas = [...new Set(data.map(({ area }) => area))];
  return (
    <div className="grid gap-3">
      <Card className="gap-0 overflow-hidden py-0">
        <Table>
          <caption className="sr-only">What each role can do</caption>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead
                scope="col"
                className="sticky left-0 z-10 bg-card px-4 py-3 text-left font-medium text-foreground"
              >
                Can
              </TableHead>
              {ROLES.map((role) => (
                <TableHead
                  key={role}
                  scope="col"
                  className={cn(
                    "w-20 px-3 py-3 text-center font-medium text-foreground capitalize sm:w-28",
                    role === mine && "bg-secondary/80",
                  )}
                >
                  <span>{role}</span>
                  {role === mine && (
                    <Badge variant="outline" className="mx-auto mt-1 block w-fit font-normal">
                      you
                    </Badge>
                  )}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {areas.map((area) => (
              <Fragment key={area}>
                <TableRow className="hover:bg-muted/60">
                  <th
                    scope="colgroup"
                    colSpan={ROLES.length + 1}
                    className="bg-muted/70 px-4 py-2 text-left text-xs font-semibold tracking-wide text-muted-foreground"
                  >
                    {/* Stays in view while the roles scroll past. */}
                    <span className="sticky left-4">{area}</span>
                  </th>
                </TableRow>
                {data
                  .filter((one) => one.area === area)
                  .map((one) => (
                    <PermissionRow key={one.key} permission={one} mine={mine} />
                  ))}
              </Fragment>
            ))}
          </TableBody>
        </Table>
      </Card>
      <p className="text-xs text-muted-foreground">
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
    <TableRow>
      <th
        scope="row"
        className="sticky left-0 z-10 min-w-40 bg-card px-4 py-2.5 text-left font-normal whitespace-normal text-foreground"
      >
        {permission.label}
        {permission.recent_login && " *"}
      </th>
      {ROLES.map((role) => {
        const may = permission.roles.includes(role);
        const Icon = may ? CheckIcon : MinusIcon;
        return (
          <TableCell
            key={role}
            className={cn("px-3 py-2.5 text-center", role === mine && "bg-secondary/60")}
          >
            <Icon
              aria-hidden
              className={cn("mx-auto size-4", may ? "text-primary" : "text-muted-foreground/60")}
            />
            <span className="sr-only">{may ? "yes" : "no"}</span>
          </TableCell>
        );
      })}
    </TableRow>
  );
}
