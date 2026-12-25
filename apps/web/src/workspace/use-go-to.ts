import { useQueryState } from "nuqs";

import { useAssistantView } from "@/features/chat";
import { useGoalsView } from "@/features/goals";
import { isWorkspacePath, navigate } from "@/lib/route";

import { focusPanel } from "./focus-panel";
import type { Place } from "./nav-items";
import { placeOf, useIntents } from "./preferences";

/** Goes to a place from any page. */
export function useGoTo(): (place: Place) => void {
  const [, setView] = useQueryState("view");
  const assistant = useAssistantView();
  const goals = useGoalsView();
  return (place) => {
    // Read now, not at the last draw: the address may have moved since.
    const onWorkspace = isWorkspacePath(window.location.pathname);
    if ("to" in place) navigate(place.to);
    else if ("panel" in place) {
      useIntents.getState().openPanel(place.panel);
      if (!onWorkspace) navigate(`/workspace?panel=${place.panel}`);
      else {
        if (assistant.isOpen || goals.isOpen) void setView(null);
        focusPanel(placeOf(place.panel).panel);
      }
    } else if (place.view === "desk") {
      if (onWorkspace) void setView(null);
      else navigate("/workspace");
    } else if (!onWorkspace) navigate(`/workspace?view=${place.view}`);
    else if (place.view === "assistant") assistant.open();
    else goals.open();
  };
}
