/** Saves a text as a file on the person's computer. */
export const downloadText = (name: string, text: string, type: string): void =>
  saveFile(name, new Blob([text], { type }));

/** Saves a file that is in memory on the person's computer. */
export function saveFile(name: string, blob: Blob): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  // Some browsers start the download after the click returns.
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
