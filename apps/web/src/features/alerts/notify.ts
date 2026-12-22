export type NotifyPermission = NotificationPermission | "unsupported";

export function notifyPermission(): NotifyPermission {
  return "Notification" in window ? Notification.permission : "unsupported";
}

export async function askToNotify(): Promise<NotifyPermission> {
  if (!("Notification" in window)) return "unsupported";
  return Notification.requestPermission();
}

/** `tag` makes two open tabs show one notification and not two. */
export function showNotification(title: string, body: string, tag: string): void {
  if (notifyPermission() !== "granted") return;
  try {
    // Constructing it is what shows it.
    const notification = new Notification(title, { body, tag });
    notification.addEventListener("click", () => window.focus());
  } catch {
    // Chrome on Android allows notifications only from a service worker. The toast still shows.
  }
}
