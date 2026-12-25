import { FileTextIcon, LoaderCircleIcon, XIcon } from "lucide-react";

import { useApi } from "@/api/context";
import type { ChatAttachment } from "@/api/types";
import { Button } from "@/components/ui/button";

import { removeFile, useFiles } from "./files";

/** The files of a question that was sent. An image shows itself. */
export function SentFiles({ files }: { files: readonly ChatAttachment[] }) {
  const api = useApi();
  return (
    <ul aria-label="Attached files" className="flex flex-wrap justify-end gap-1.5">
      {files.map((file) => {
        const url = api.attachmentUrl(file.id);
        const isImage = url !== null && file.media_type.startsWith("image/");
        const name = (
          <>
            {isImage ? (
              <img src={url} alt="" className="size-16 rounded-md object-cover" />
            ) : (
              <FileTextIcon aria-hidden className="size-4 shrink-0" />
            )}
            <span className={isImage ? "sr-only" : "truncate"}>{file.name}</span>
          </>
        );
        const look = "flex max-w-56 items-center gap-1.5 rounded-lg border bg-muted/50 text-xs";
        return (
          <li key={file.id}>
            {url === null ? (
              <span className={`${look} px-2 py-1.5`}>{name}</span>
            ) : (
              <a
                href={url}
                target="_blank"
                rel="noreferrer"
                title={file.name}
                className={`${look} outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring ${isImage ? "p-0.5" : "px-2 py-1.5"}`}
              >
                {name}
              </a>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** The files that wait in the box, each with what became of it. */
export function WaitingFiles() {
  const api = useApi();
  const files = useFiles((state) => state.files);
  if (!files.length) return null;
  return (
    <ul aria-label="Files to send" className="flex flex-wrap gap-1.5 px-1 pt-1">
      {files.map(({ key, name, attachment, error }) => (
        <li
          key={key}
          className={`flex max-w-full items-center gap-1.5 rounded-lg border py-1 pr-1 pl-2 text-xs ${error ? "border-destructive bg-destructive/10" : "bg-muted/50"}`}
        >
          {attachment?.media_type.startsWith("image/") && api.attachmentUrl(attachment.id) ? (
            <img
              src={api.attachmentUrl(attachment.id) ?? ""}
              alt=""
              className="size-6 rounded object-cover"
            />
          ) : !attachment && !error ? (
            <LoaderCircleIcon
              aria-label="Uploading"
              className="size-3.5 animate-spin motion-reduce:animate-none"
            />
          ) : (
            <FileTextIcon aria-hidden className="size-3.5 shrink-0" />
          )}
          {error ? (
            <span role="alert" className="text-destructive">
              {error.includes(name) ? error : `${name}: ${error}`}
            </span>
          ) : (
            <span className="max-w-40 truncate">{name}</span>
          )}
          <Button
            type="button"
            size="icon-xs"
            variant="ghost"
            aria-label={`Remove ${name}`}
            onClick={() => removeFile(api, key)}
          >
            <XIcon aria-hidden />
          </Button>
        </li>
      ))}
    </ul>
  );
}
