import { DownloadIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { Button } from "@/components/ui/button";
import { csvName, toCsv, type Column } from "@/lib/csv";
import { downloadText } from "@/lib/download";

/** The most pages one file holds, so that a press never reads a log of years for minutes. */
const MOST_PAGES = 200;

interface Loaded<Row> {
  rows: Row[];
  /** False when there was more than one file may hold. */
  isWhole: boolean;
}

/** Reads a list to its end, or to the most that one file holds. */
export async function readPages<Row, Cursor>(
  read: (cursor: Cursor | null) => Promise<{ rows: readonly Row[]; next: Cursor | null }>,
): Promise<Loaded<Row>> {
  const rows: Row[] = [];
  let cursor: Cursor | null = null;
  for (let page = 0; page < MOST_PAGES; page++) {
    const found: { rows: readonly Row[]; next: Cursor | null } = await read(cursor);
    rows.push(...found.rows);
    cursor = found.next;
    if (cursor === null) return { rows, isWhole: true };
  }
  return { rows, isWhole: false };
}

/** Saves a list as a CSV file. `load` gives every row, also those that the screen hasn't loaded. */
export function ExportButton<Row>({
  what,
  fileName,
  columns,
  load,
  disabled = false,
}: {
  /** What the list holds, such as "orders". */
  what: string;
  fileName: string;
  columns: readonly Column<Row>[];
  load: () => Promise<Loaded<Row>>;
  disabled?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      const { rows, isWhole } = await load();
      // The mark at the start tells Excel that the file is UTF-8.
      downloadText(csvName(fileName), `\uFEFF${toCsv(columns, rows)}`, "text/csv;charset=utf-8");
      if (!isWhole) toast.warning(`The file has only the newest ${rows.length} ${what}.`);
    } catch (error) {
      toast.error(`The file was not made. ${errorMessage(error)}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button
      size="xs"
      variant="ghost"
      className="text-muted-foreground"
      aria-label={`Export ${what} as CSV`}
      title={`Export ${what} as a CSV file for a spreadsheet`}
      disabled={disabled || busy}
      onClick={() => void save()}
    >
      <DownloadIcon />
      {busy ? "Exporting" : "CSV"}
    </Button>
  );
}
