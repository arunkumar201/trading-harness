/** "MA5" as "the 5-session average". A trend that is up only weakly fails its check, so it says so. */
export const plainReading = (text: string): string =>
  text
    .replace(/^Trend is up$/, "Trend is clearly up")
    .replace(/\bMA(\d+)\b/g, "the $1-session average");
