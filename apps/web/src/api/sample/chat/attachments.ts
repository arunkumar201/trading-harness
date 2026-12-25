import { checkFile, typeOf } from "@/lib/attachments";

import { ApiError } from "../../client";
import type { ChatAttachment } from "../../types";
import { newId } from "../ids";

/** The files of the sample chat. They stay in this tab and are gone after a reload. */
export class SampleFiles {
  private readonly items = new Map<string, { kept: ChatAttachment; url: string | null }>();

  add(file: File): ChatAttachment {
    const problem = checkFile(file.name, file.size);
    if (problem) throw new ApiError("invalid_request", problem, 422);
    const media_type = typeOf(file.name) ?? "";
    const kept = { id: newId("file"), name: file.name, media_type, size: file.size };
    // Not every test environment can make an address for a file.
    const url = typeof URL.createObjectURL === "function" ? URL.createObjectURL(file) : null;
    this.items.set(kept.id, { kept, url });
    return kept;
  }

  get(ids: readonly string[]): ChatAttachment[] {
    return ids.flatMap((id) => this.items.get(id)?.kept ?? []);
  }

  url(id: string): string | null {
    return this.items.get(id)?.url ?? null;
  }

  remove(id: string): void {
    const url = this.url(id);
    if (url) URL.revokeObjectURL(url);
    this.items.delete(id);
  }
}
