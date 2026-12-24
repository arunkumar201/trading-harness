import { type Customer, type Invitation, type NewLink, type Offer, ROLES } from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

export const newLink = object<NewLink>({ id: text, secret: text, expires_at: text });

export const invitationList = object({
  invitations: list(
    object<Invitation>({
      id: text,
      role: nullable(oneOf(ROLES)),
      user: nullable(text),
      expires_at: text,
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
