import {
  ActivityIcon,
  CircleHelpIcon,
  CookieIcon,
  FileTextIcon,
  ListChecksIcon,
  ShieldCheckIcon,
  TriangleAlertIcon,
} from "lucide-react";
import type { ReactNode } from "react";

import { useSession } from "@/api/queries";
import { SideScreen } from "@/components/side-screen";
import { StartPage } from "@/features/guide/start-page";
import { HelpPage } from "@/features/help/help-page";
import { TOPICS } from "@/features/help/topics";
import { LegalPage } from "@/features/legal/legal-page";
import { LEGAL } from "@/features/legal/texts";
import { SignedInAs } from "@/features/session/signed-in-as";
import { StatusPage } from "@/features/status/status-page";
import { backToWorkspace, navigate, signInPath } from "@/lib/route";

const HELP = [
  { path: "/start", title: "First steps", icon: ListChecksIcon },
  { path: "/help", title: "Help", icon: CircleHelpIcon },
  { path: "/status", title: "Status", icon: ActivityIcon },
];
const NOTICES = [
  { path: "/legal/risk", title: "Risk notice", icon: TriangleAlertIcon },
  { path: "/legal/terms", title: "Terms", icon: FileTextIcon },
  { path: "/legal/privacy", title: "Privacy", icon: ShieldCheckIcon },
  { path: "/legal/cookies", title: "Cookies", icon: CookieIcon },
];

interface Page {
  title: string;
  lead: string;
  body: ReactNode;
}

function pageAt(path: string): Page | null {
  if (path === "/start") {
    return {
      title: "First steps",
      lead: "A step counts as done when you have done it in the app. Take them in any order.",
      body: <StartPage />,
    };
  }
  if (path === "/status") {
    return {
      title: "Status",
      lead: "Whether each part of the app works now, and how fresh its data is.",
      body: <StatusPage />,
    };
  }
  if (path === "/help") {
    return {
      title: "Help",
      lead: "How to do the main things, and every keyboard shortcut.",
      body: <HelpPage topic={null} />,
    };
  }
  const topic = TOPICS.find(({ id }) => path === `/help/${id}`);
  if (topic) {
    return { title: topic.title, lead: topic.lead, body: <HelpPage topic={topic} /> };
  }
  const notice = LEGAL.find(({ id }) => path === `/legal/${id}`);
  return notice
    ? { title: notice.title, lead: notice.lead, body: <LegalPage notice={notice} /> }
    : null;
}

/** Help, the status of the app and the notices. Without a sign-in, the notices alone. */
export function InfoScreen({ path }: { path: string }) {
  const session = useSession().data;
  const isOutside = Boolean(session?.required && !session.authenticated);
  const page = pageAt(path);
  return (
    <SideScreen
      name={isOutside ? "Notices" : "Help and notices"}
      back={
        isOutside
          ? { title: "Sign in", go: () => navigate(signInPath()) }
          : { title: "Workspace", go: backToWorkspace }
      }
      aside={<SignedInAs compact />}
      groups={[
        ...(isOutside ? [] : [{ title: "Help", places: HELP }]),
        { title: "Notices", places: NOTICES },
      ]}
      path={path}
      title={page?.title ?? "There is no such page"}
      lead={page?.lead ?? "Choose one from the menu."}
    >
      {page?.body}
    </SideScreen>
  );
}
