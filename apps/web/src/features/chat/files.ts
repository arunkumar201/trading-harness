/** The files that wait in the box for the next question, and their uploading. */
import { create } from "zustand";

import { errorMessage, type HarnessApi } from "@/api/client";
import type { ChatAttachment } from "@/api/types";
import { checkFile, MAX_FILES, MAX_TOTAL_BYTES } from "@/lib/attachments";

import { localId } from "./store";

/** What the server is sent when a person adds files and writes nothing. It knows these words. */
export const ONLY_FILES = "See the attached files.";

export interface PendingFile {
  key: string;
  name: string;
  /** Null while it is on its way. */
  attachment: ChatAttachment | null;
  error: string | null;
}

export const useFiles = create<{ files: PendingFile[] }>()(() => ({ files: [] }));

const change = (key: string, patch: Partial<PendingFile>) =>
  useFiles.setState(({ files }) => ({
    files: files.map((file) => (file.key === key ? { ...file, ...patch } : file)),
  }));

export function addFiles(api: HarnessApi, added: Iterable<File>): void {
  for (const file of added) {
    const { files } = useFiles.getState();
    const good = files.filter((one) => !one.error);
    const total = good.reduce((sum, one) => sum + (one.attachment?.size ?? 0), file.size);
    const error =
      checkFile(file.name, file.size) ??
      (good.length >= MAX_FILES ? `A message takes ${MAX_FILES} files at most.` : null) ??
      (total > MAX_TOTAL_BYTES ? "The files of one message may be 10 MB together." : null);
    const key = localId();
    useFiles.setState({ files: [...files, { key, name: file.name, attachment: null, error }] });
    if (error) continue;
    api.uploadAttachment(file).then(
      (attachment) => {
        // Taken out again while it was on its way: don't leave it on the server.
        if (useFiles.getState().files.some((one) => one.key === key)) change(key, { attachment });
        else void api.removeAttachment(attachment.id).catch(() => {});
      },
      (problem: unknown) => change(key, { error: errorMessage(problem) }),
    );
  }
}

export function removeFile(api: HarnessApi, key: string): void {
  const { files } = useFiles.getState();
  const gone = files.find((file) => file.key === key)?.attachment;
  useFiles.setState({ files: files.filter((file) => file.key !== key) });
  // The server forgets an unsent file by itself after a day.
  if (gone) void api.removeAttachment(gone.id).catch(() => {});
}

export const uploading = (files: readonly PendingFile[]): boolean =>
  files.some((file) => !file.attachment && !file.error);

export const ready = (files: readonly PendingFile[]): ChatAttachment[] =>
  files.flatMap((file) => (file.attachment ? [file.attachment] : []));

export const clearFiles = (): void => useFiles.setState({ files: [] });

/** Puts files that could not be sent back into the box. */
export const restoreFiles = (attachments: readonly ChatAttachment[]): void =>
  useFiles.setState(({ files }) => ({
    files: [
      ...attachments.map((attachment) => ({
        key: localId(),
        name: attachment.name,
        attachment,
        error: null,
      })),
      ...files,
    ],
  }));
