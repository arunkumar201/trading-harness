import {
  type CompanyLogin,
  type CompanyLoginSettings,
  type CompanySettings,
  type Customer,
  type Invitation,
  type NewLink,
  type Offer,
  type PlatformPage,
  ROLES,
  type UsShares,
} from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

export const newLink = object<NewLink>({
  id: text,
  secret: nullable(text),
  expires_at: text,
  sent_to: nullable(text),
  mail_failed: (value) => value === true,
});

export const companyLogin = object<CompanyLogin>({
  available: flag,
  redirect_uri: nullable(text),
  settings: nullable(
    object<CompanyLoginSettings>({
      issuer: text,
      client_id: text,
      has_secret: flag,
      label: text,
      domains: list(text),
      new_role: nullable(oneOf(ROLES)),
      enabled: flag,
      changed_at: text,
    }),
  ),
});

export const companySettings = object<CompanySettings>({
  country: text,
  home_market: text,
  currency: text,
  time_zone: text,
  currency_locked: nullable(text),
  markets: list(
    object<CompanySettings["markets"][number]>({
      code: text,
      name: text,
      country: text,
      currency: text,
      time_zone: text,
    }),
  ),
});

export const usShares = object<UsShares>({ on: flag, available: flag, why_not: nullable(text) });

export const invitationList = object({
  invitations: list(
    object<Invitation>({
      id: text,
      role: nullable(oneOf(ROLES)),
      user: nullable(text),
      created_at: text,
      expires_at: text,
      email: nullable(text),
    }),
  ),
});

export const offer = object<Offer>({
  organisation: object({ slug: text, name: text }),
  role: nullable(oneOf(ROLES)),
  user: nullable(text),
});

export const customer = object<Customer>({
  slug: text,
  name: text,
  created_at: text,
  suspended: flag,
  closed_at: nullable(text),
  people: nullable(number),
});

export const customerList = object({
  organisations: list(customer),
  why_no_more: nullable(text),
});

export const platformPage = object<PlatformPage>({
  entries: list(
    object({ seq: number, at: text, actor: text, action: text, organisation: nullable(text) }),
  ),
  next: nullable(number),
});
