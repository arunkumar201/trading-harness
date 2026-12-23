import { ApiError, type CallOptions } from "../client";
import { ROLES, type RequestBody, type Session } from "../types";
import { flag, nullable, object, oneOf, text } from "./decode";
import { isStatus } from "./errors";
import type { Transport } from "./transport";

const PATH = "/api/v1/session";
const session = object<Session>({
  required: flag,
  authenticated: flag,
  role: nullable(oneOf(ROLES)),
  name: nullable(text),
});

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
export async function signIn(transport: Transport, password: string, name?: string): Promise<void> {
  try {
    await transport.send(PATH, {
      method: "POST",
      body: (name ? { name, password } : { password }) satisfies RequestBody<"LoginRequest">,
    });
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

export async function signOut(transport: Transport): Promise<void> {
  try {
    await transport.send(PATH, { method: "DELETE" });
  } catch (error) {
    // The session is already over.
    if (!isStatus(error, 401)) throw error;
  }
}
