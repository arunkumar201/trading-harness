import type { ResearchEvent } from "../types";
import { researchEvent } from "./analyst-shapes";
import { decoded, parseJson } from "./errors";
import { readSse } from "./sse";
import type { Transport } from "./transport";

/** The timeline of a run: all of it so far, then each new step until the run ends. */
export async function* streamResearch(
  http: Transport,
  id: string,
  signal: AbortSignal | undefined,
): AsyncGenerator<ResearchEvent> {
  const path = `/api/v1/research/runs/${encodeURIComponent(id)}/events`;
  const body = await http.stream(path, { signal });
  for await (const { event, data } of readSse(body, { signal })) {
    const json = parseJson(data, 200);
    const found = decoded(() => researchEvent(event, json), 200);
    if (found) yield found;
  }
}
