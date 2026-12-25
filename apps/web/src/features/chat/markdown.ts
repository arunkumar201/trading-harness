/**
 * What an answer may link to. The text comes from a model, so it is not trusted: only https links
 * with no login in them are links, and the label can't hide where one goes.
 */

/** Characters that reorder the text around them, which could turn the host backwards. */
const DIRECTION_MARKS = /[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g;

export interface SafeLink {
  url: string;
  label: string;
  /** Null when the label is the address itself, so there is nothing more to say. */
  host: string | null;
}

export function safeLink(label: string, address: string): SafeLink | null {
  const url = URL.canParse(address) ? new URL(address) : null;
  if (url?.protocol !== "https:" || url.username || url.password) return null;
  const isAddress = label === url.href || `${label}/` === url.href;
  return {
    url: url.href,
    label: label.replace(DIRECTION_MARKS, ""),
    host: isAddress ? null : url.host,
  };
}
