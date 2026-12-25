import { FEATURES, SOLUTIONS } from "../catalog";

export interface MenuLink {
  to: string;
  title: string;
  blurb?: string;
}

export const PRODUCT: readonly MenuLink[] = [
  { to: "/features", title: "All features", blurb: "What works today and what is coming." },
  ...FEATURES.filter(({ slug }) =>
    ["paper-trading", "risk-limits", "research", "backtests", "assistant"].includes(slug),
  ).map(({ slug, title, blurb }) => ({ to: `/features/${slug}`, title, blurb })),
];

export const FOR: readonly MenuLink[] = SOLUTIONS.map(({ slug, title, blurb }) => ({
  to: `/solutions/${slug}`,
  title,
  blurb,
}));

export const DIRECT: readonly MenuLink[] = [
  { to: "/integrations", title: "Integrations" },
  { to: "/security", title: "Security" },
  { to: "/pricing", title: "Pricing" },
  { to: "/docs", title: "Docs" },
];

export const COLUMNS: readonly { title: string; links: readonly MenuLink[] }[] = [
  { title: "Product", links: PRODUCT },
  { title: "Solutions", links: FOR },
  {
    title: "Explore",
    links: [
      ...DIRECT,
      { to: "/changelog", title: "Changelog" },
      { to: "/status", title: "Status" },
    ],
  },
  {
    title: "Company",
    links: [
      { to: "/about", title: "About" },
      { to: "/contact", title: "Contact" },
      { to: "/signup", title: "Get access" },
    ],
  },
  {
    title: "Legal",
    links: [
      { to: "/legal/risk", title: "Risk notice" },
      { to: "/legal/terms", title: "Terms" },
      { to: "/legal/privacy", title: "Privacy" },
      { to: "/legal/cookies", title: "Cookies" },
    ],
  },
];
