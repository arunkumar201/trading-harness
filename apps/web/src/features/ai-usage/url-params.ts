import { parseAsStringLiteral } from "nuqs";

/** `ai_days`: how far back the usage goes. */
export const DAY_CHOICES = ["7", "30", "90"] as const;
export const DAYS_PARAM = parseAsStringLiteral(DAY_CHOICES).withDefault("30");
