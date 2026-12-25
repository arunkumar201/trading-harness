import { WebSpeechDictationAdapter } from "@assistant-ui/react";
import { MicIcon, SquareIcon } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { personalKey } from "@/lib/belongings";

const TOLD_KEY = "harness.voice-told";
/** The adapter says nothing when the browser stops by itself, so it is looked at. */
const LOOK_MS = 300;

const wasTold = (): boolean => {
  try {
    return localStorage.getItem(personalKey(TOLD_KEY)) !== null;
  } catch {
    return false;
  }
};

/**
 * Speaks into the box through the browser's own speech recognition. It only writes the words: the
 * person still presses Send. Not shown where the browser can't do it.
 */
export function MicButton({ onWords }: { onWords: (words: string) => void }) {
  const [listening, setListening] = useState(false);
  const [asking, setAsking] = useState(false);
  const session = useRef<ReturnType<WebSpeechDictationAdapter["listen"]> | null>(null);
  const timer = useRef<ReturnType<typeof setInterval>>(undefined);

  const end = useCallback(() => {
    clearInterval(timer.current);
    session.current?.cancel();
    session.current = null;
    setListening(false);
  }, []);
  useEffect(() => end, [end]);

  if (!WebSpeechDictationAdapter.isSupported()) return null;

  const start = () => {
    try {
      const started = new WebSpeechDictationAdapter({ interimResults: false }).listen();
      started.onSpeech(({ transcript }) => onWords(transcript.trim()));
      session.current = started;
      setListening(true);
      timer.current = setInterval(() => {
        const { status } = started;
        if (status.type !== "ended") return;
        if (status.reason === "error") {
          toast.error("Voice typing stopped. Check that the microphone is allowed.");
        }
        end();
      }, LOOK_MS);
    } catch {
      toast.error("Voice typing could not start.");
    }
  };

  const agree = () => {
    try {
      localStorage.setItem(personalKey(TOLD_KEY), "yes");
    } catch {
      // Then it is said again next time.
    }
    start();
  };

  const label = listening ? "Stop voice typing" : "Voice typing";
  return (
    <>
      <Button
        type="button"
        size="icon-sm"
        variant={listening ? "secondary" : "ghost"}
        className="shrink-0 rounded-full text-muted-foreground"
        aria-label={label}
        aria-pressed={listening}
        title={label}
        onClick={() => (listening ? end() : wasTold() ? start() : setAsking(true))}
      >
        {listening ? (
          <SquareIcon aria-hidden className="size-3 fill-current text-destructive" />
        ) : (
          <MicIcon aria-hidden />
        )}
      </Button>
      <AlertDialog open={asking} onOpenChange={setAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Use voice typing?</AlertDialogTitle>
            <AlertDialogDescription>
              Your browser turns your speech into text. Some browsers send the audio to their
              vendor&apos;s servers to do it. The words go into the box, and nothing is sent until
              you press Send.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={agree}>Start listening</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
