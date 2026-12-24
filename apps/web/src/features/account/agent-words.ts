// The first that fits. Most browsers also name the ones they come from.
const BROWSERS: [RegExp, string][] = [
  [/Edg(e|A|iOS)?\//, "Edge"],
  [/OPR\//, "Opera"],
  [/SamsungBrowser\//, "Samsung Internet"],
  [/Firefox\/|FxiOS\//, "Firefox"],
  [/Chrome\/|CriOS\//, "Chrome"],
  [/Safari\//, "Safari"],
];
const SYSTEMS: [RegExp, string][] = [
  [/iPhone|iPad/, "iOS"],
  [/Android/, "Android"],
  [/Windows/, "Windows"],
  [/Macintosh|Mac OS X/, "macOS"],
  [/CrOS/, "ChromeOS"],
  [/Linux|X11/, "Linux"],
];

const first = (agent: string, from: [RegExp, string][]): string | undefined =>
  from.find(([pattern]) => pattern.test(agent))?.[1];

/** "Firefox on Linux". A browser can claim to be another one, so this is only a hint. */
export function agentWords(agent: string | null): string {
  if (!agent) return "Unknown browser";
  const [browser, system] = [first(agent, BROWSERS), first(agent, SYSTEMS)];
  if (!browser) return system ? `Something on ${system}` : "Unknown browser";
  return system ? `${browser} on ${system}` : browser;
}

export const isPhone = (agent: string | null): boolean =>
  /iPhone|Android.*Mobile/.test(agent ?? "");
