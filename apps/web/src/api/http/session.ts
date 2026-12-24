import { ApiError, type CallOptions, type SignInAnswer } from "../client";
import {
  type CompanyAnswer,
  ROLES,
  type RequestBody,
  type Session,
  type SignInWays,
} from "../types";
import { flag, nullable, number, object, oneOf, text } from "./decode";
import { badResponse, isStatus } from "./errors";
import type { Transport } from "./transport";

const PATH = "/api/v1/session";
const NEXT = ["code", "change_password", "set_up_two_step"] as const;
const session = object<Session>({
  required: flag,
  authenticated: flag,
  role: nullable(oneOf(ROLES)),
  name: nullable(text),
  next: nullable(oneOf(NEXT)),
  setup: nullable(oneOf(["open", "closed"] as const)),
  seconds_left: nullable(number),
  idle_seconds_left: nullable(number),
  organisation: nullable(object({ slug: text, name: text })),
  operator: (value) => value === true,
  company: (value) => value === true,
});
const ways = object<SignInWays>({ forgot_password: flag, company: nullable(text) });
const companyAddress = object({ url: text });
const secondStep = object({ next: oneOf(["code"] as const) });

export async function getSession(
  transport: Transport,
  { signal }: CallOptions = {},
): Promise<Session> {
  try {
    return await transport.json(PATH, session, { signal });
  } catch (error) {
    // A backend from before the sign-in. It says 401 here, and everywhere, when it wants a token,
    // which a page can't give. The panels then show its reason.
    if (isStatus(error, 404) || isStatus(error, 401)) {
      return { required: false, authenticated: false, role: null, name: null };
    }
    throw error;
  }
}

/** The password is sent once and kept nowhere. The backend answers with an httpOnly cookie. */
export async function signIn(
  transport: Transport,
  password: string,
  name?: string,
  organisation?: string,
): Promise<SignInAnswer> {
  try {
    const answer = await transport.jsonOrNothing(PATH, secondStep, {
      method: "POST",
      body: (name
        ? { name, password, ...(organisation && { organisation }) }
        : { password }) satisfies RequestBody<"LoginRequest">,
    });
    return answer?.next;
  } catch (error) {
    if (isStatus(error, 401)) {
      throw new ApiError(
        "unauthorized",
        `That ${name ? "name or " : ""}password wasn't accepted. Check it and try again.`,
        401,
      );
    }
    throw error;
  }
}

export async function getSignInWays(
  transport: Transport,
  organisation: string | null,
  { signal }: CallOptions = {},
): Promise<SignInWays> {
  const of = organisation ? `?organisation=${encodeURIComponent(organisation)}` : "";
  return transport.json(`${PATH}/ways${of}`, ways, { signal });
}

export async function startCompanySignIn(
  transport: Transport,
  organisation: string | null,
  again = false,
): Promise<string> {
  const { url } = await transport.json(`${PATH}/company`, companyAddress, {
    method: "POST",
    body: { organisation, again } satisfies RequestBody<"CompanyStartRequest">,
  });
  // The browser goes there next, so it must be a web page and nothing that runs here.
  if (!url.startsWith("https://")) throw badResponse(200, "url");
  return url;
}

export async function finishCompanySignIn(
  transport: Transport,
  answer: CompanyAnswer,
): Promise<SignInAnswer> {
  const next = await transport.jsonOrNothing(`${PATH}/company/finish`, secondStep, {
    method: "POST",
    body: answer satisfies RequestBody<"CompanyFinishRequest">,
  });
  return next?.next;
}

export async function signOut(transport: Transport): Promise<void> {
  try {
    await transport.send(PATH, { method: "DELETE" });
  } catch (error) {
    // The session is already over.
    if (!isStatus(error, 401)) throw error;
  }
}
