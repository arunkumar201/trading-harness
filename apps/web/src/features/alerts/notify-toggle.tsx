import { useState } from "react";

import { Button } from "@/components/ui/button";

import { useAlerts } from "./alert-store";
import { askToNotify, notifyPermission } from "./notify";

/** Asks for the browser's permission only when pressed. */
export function NotifyToggle() {
  const notify = useAlerts((state) => state.notify);
  const setNotify = useAlerts((state) => state.setNotify);
  const [permission, setPermission] = useState(notifyPermission);
  if (permission === "unsupported") return null;

  if (permission === "denied") {
    return (
      <p role="status">
        This browser blocks notifications for this page. You can allow them in the site settings.
      </p>
    );
  }
  const isOn = notify && permission === "granted";
  return (
    <Button
      variant="outline"
      size="xs"
      onClick={async () => {
        if (isOn) {
          setNotify(false);
          return;
        }
        const answer = await askToNotify();
        setPermission(answer);
        setNotify(answer === "granted");
      }}
    >
      {isOn ? "Turn off browser notifications" : "Turn on browser notifications"}
    </Button>
  );
}
