/** Which files a chat question takes. The server checks the same, and the bytes too. */
const TYPES: Record<string, string> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  webp: "image/webp",
  pdf: "application/pdf",
  txt: "text/plain",
  csv: "text/csv",
  md: "text/markdown",
};

export const ACCEPT = Object.keys(TYPES)
  .map((ending) => `.${ending}`)
  .join(",");
export const MAX_FILES = 5;
export const MAX_TOTAL_BYTES = 10 * 1024 * 1024;

export const typeOf = (name: string): string | null =>
  TYPES[name.slice(name.lastIndexOf(".") + 1).toLowerCase()] ?? null;

/** Why this file is not taken, or null when it is. */
export function checkFile(name: string, size: number): string | null {
  const type = typeOf(name);
  if (!type) return `${name}: add a PNG, JPEG, WebP, PDF, TXT, CSV or MD file.`;
  const isText = type.startsWith("text/");
  if (size > (isText ? 200 * 1024 : 5 * 1024 * 1024)) {
    return `${name} is over ${isText ? "200 KB" : "5 MB"}.`;
  }
  return size ? null : `${name} is empty.`;
}
