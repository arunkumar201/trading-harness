import { errorMessage } from "@/api/client";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";

/** Stands in for the login page of a real broker. */
export function PracticeLogin({
  title,
  busy,
  error,
  onAllow,
  onClose,
  onClosed,
}: {
  title: string;
  busy: boolean;
  error: unknown;
  onAllow: () => void;
  onClose: () => void;
  /** Once the dialog is gone, to put the focus somewhere that is still there. */
  onClosed: () => void;
}) {
  return (
    <AlertDialog open onOpenChange={() => !busy && onClose()}>
      <AlertDialogContent
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          onClosed();
        }}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>Practice login: {title}</AlertDialogTitle>
          <AlertDialogDescription>
            This is not a real broker, and there is no password to type. A real broker would show
            its own login page here. Allow this app to read the made-up holdings and cash? It can’t
            place orders.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {error !== null && (
          <p role="alert" className="text-destructive">
            {errorMessage(error)}
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
          <Button disabled={busy} onClick={onAllow}>
            {busy ? "Connecting" : "Allow"}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
