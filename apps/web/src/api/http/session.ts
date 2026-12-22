import { ApiError } from "../client";
import { isStatus } from "./errors";
import type { Transport } from "./transport";

const PATH = "/api/v1/session";

/** The token is sent once and kept nowhere. The backend answers with an httpOnly cookie. */
export async function signIn(transport: Transport, token: string): Promise<void> {
  try {
    await transport.send(PATH, { method: "POST", body: { token } });
  } catch (error) {
    if (isStatus(error, 404)) {
      throw new ApiError(
        "sign_in_unavailable",
        "This backend has no browser sign-in yet. Set HARNESS_API_TOKEN for the Vite server and restart it.",
        404,
      );
    }
    if (isStatus(error, 401)) {
      throw new ApiError(
        "unauthorized",
        "That access token wasn't accepted. Check it and try again.",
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
    // Leaving would lead to a sign-in that this backend can't do.
    if (isStatus(error, 404)) {
      throw new ApiError(
        "sign_in_unavailable",
        "This backend has no browser sign-in yet, so there is nothing to sign out of.",
        404,
      );
    }
    // The session is already over.
    if (!isStatus(error, 401)) throw error;
  }
}
