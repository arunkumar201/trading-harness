import { useQuery } from "@tanstack/react-query";
import { useLayoutEffect } from "react";

import { useApi } from "@/api/context";
import { companySettings } from "@/api/queries";
import { INDIA, isKnownZone, useDisplay, type Display } from "@/lib/display";
import { INDIAN_EXCHANGES } from "@/lib/instrument";

import { usePreferences } from "./preferences";

/** What someone gets who chooses nothing: the company's values, and India's until they are there. */
export function useCompanyDisplay(isIn = true): Display {
  const api = useApi();
  const { data } = useQuery({ ...companySettings(api), enabled: isIn && api.kind === "api" });
  if (!data) return INDIA;
  const { time_zone, currency, home_market } = data;
  return {
    zone: isKnownZone(time_zone) ? time_zone : INDIA.zone,
    numbers: currency === "INR" ? "indian" : "western",
    money: null,
    market: INDIAN_EXCHANGES.find((code) => code === home_market) ?? INDIA.market,
  };
}

/**
 * Shows times and numbers as this person chose, on every screen. Call it above all of them: it draws
 * them again when a choice changes. `isIn` is false until the backend answers this person.
 */
export function useDisplaySync(isIn: boolean): void {
  const company = useCompanyDisplay(isIn);
  const { time_zone, numbers, first_market } = usePreferences((state) => state.display);
  const next: Display = {
    // Chosen in another browser, which may know more zones than this one.
    zone: time_zone && isKnownZone(time_zone) ? time_zone : company.zone,
    numbers: numbers ?? company.numbers,
    money: numbers,
    market: first_market ?? company.market,
  };
  const now = useDisplay();
  const isSame =
    now.zone === next.zone &&
    now.numbers === next.numbers &&
    now.money === next.money &&
    now.market === next.market;
  // Before the browser paints, so that nobody sees the old ones.
  useLayoutEffect(() => {
    if (!isSame) useDisplay.setState(next);
  });
}
