import {
  MinusIcon,
  PencilLineIcon,
  SquareIcon,
  Trash2Icon,
  TrendingUpIcon,
  type LucideIcon,
} from "lucide-react";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { labelOf } from "@/lib/instrument";
import { useIntents, type DrawingKind } from "@/workspace/preferences";

import { describeDrawing, DRAWING_NAME, type Drawing } from "./drawing";
import { useDrawings, useSymbolDrawings } from "./store";

const TOOLS: readonly [DrawingKind, LucideIcon][] = [
  ["trend", TrendingUpIcon],
  ["level", MinusIcon],
  ["range", SquareIcon],
];

interface Props {
  symbol: string;
  canShow: (drawing: Drawing) => boolean;
}

/** The drawing tools, and what is drawn on this stock. */
export function DrawingsMenu({ symbol, canShow }: Props) {
  const [open, setOpen] = useState(false);
  const chose = useRef(false);
  const tools = useRef<HTMLDivElement>(null);
  const startDrawing = useIntents((state) => state.startDrawing);
  const drawings = useSymbolDrawings(symbol);
  const remove = useDrawings((state) => state.remove);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" className="h-7 gap-1 px-1.5 text-xs has-[>svg]:px-1.5">
          <PencilLineIcon aria-hidden className="size-3.5" />
          <span className="@max-md:sr-only @3xl:@max-4xl:sr-only">Draw</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        aria-label="Drawings"
        className="w-80 p-2"
        onCloseAutoFocus={(event) => {
          // The chart takes the focus to place the points. Don't pull it back to the button.
          if (chose.current) event.preventDefault();
          chose.current = false;
        }}
      >
        <div ref={tools} className="flex gap-1">
          {TOOLS.map(([kind, Icon]) => (
            <Button
              key={kind}
              variant="outline"
              size="sm"
              className="flex-1 px-1.5 text-xs has-[>svg]:px-1.5"
              onClick={() => {
                chose.current = true;
                setOpen(false);
                startDrawing(kind);
              }}
            >
              <Icon aria-hidden />
              {DRAWING_NAME[kind]}
            </Button>
          ))}
        </div>
        {drawings.length ? (
          <ul
            aria-label={`Drawings on ${labelOf(symbol)}`}
            className="mt-2 max-h-60 overflow-y-auto"
          >
            {drawings.map((drawing) => (
              <li key={drawing.id} className="flex items-center gap-2 border-t py-1 text-xs">
                <span className="min-w-0 flex-1">
                  {describeDrawing(drawing)}
                  {!canShow(drawing) && (
                    <span className="block text-muted-foreground">
                      Not shown: outside the bars of this timeframe.
                    </span>
                  )}
                </span>
                <Button
                  variant="ghost"
                  size="icon-xs"
                  aria-label={`Delete ${describeDrawing(drawing)}`}
                  onClick={() => {
                    remove(symbol, drawing.id);
                    // This button is about to go, and the keyboard must not be left nowhere.
                    tools.current?.querySelector("button")?.focus();
                  }}
                >
                  <Trash2Icon aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-xs text-muted-foreground">
            Nothing is drawn on {labelOf(symbol)} yet. Drawings stay in this browser.
          </p>
        )}
      </PopoverContent>
    </Popover>
  );
}
