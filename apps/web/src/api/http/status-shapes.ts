import type { DataFreshness, GuideData, GuideStep, StatusData, StatusPart } from "../types";
import { flag, list, nullable, object, oneOf, text } from "./decode";

export const statusData = object<StatusData>({
  overall: oneOf(["ok", "limited", "problems", "down"]),
  checked_at: text,
  parts: list(
    object<StatusPart>({
      key: text,
      title: text,
      state: oneOf(["ok", "limited", "down", "off"]),
      detail: text,
    }),
  ),
  data: list(
    object<DataFreshness>({
      key: oneOf(["daily", "live", "forecasts", "news"]),
      title: text,
      state: oneOf(["ok", "late", "sample", "none"]),
      as_of: nullable(text),
      at: nullable(text),
      detail: text,
    }),
  ),
});

const steps = list(
  object<GuideStep>({
    key: oneOf([
      "admin",
      "company",
      "admins_two_step",
      "people",
      "limits",
      "prices",
      "model",
      "two_step",
      "watchlist",
      "question",
      "backtest",
      "order",
    ]),
    done: flag,
  }),
);
export const guideData = object<GuideData>({ hidden: flag, workspace: steps, you: steps });
