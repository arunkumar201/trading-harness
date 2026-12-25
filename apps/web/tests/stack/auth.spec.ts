import { expect, type Browser, type Page, type Request } from "@playwright/test";
import { createHmac } from "node:crypto";

import { banner, checkAccessibility, PASSWORD, signIn, test } from "./fixtures";

const OWN = "four quiet green lamps";
const OTHER = "seven loud blue kites";

/** The code an authenticator app shows. A code works once, so ask for the next one when needed. */
function codeFor(secret: string, stepsAhead = 0): string {
  // The base32 alphabet.
  const bits = [...secret]
    .map(
      (letter) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(letter).toString(2).padStart(5, "0"), // pragma: allowlist secret
    )
    .join("");
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((byte) => Number.parseInt(byte, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + stepsAhead));
  const digest = createHmac("sha1", key).update(counter).digest();
  const start = (digest.at(-1) ?? 0) & 15;
  return String((digest.readUInt32BE(start) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

/** A browser on another computer, which has never been here. */
async function newComputer(browser: Browser, url: string): Promise<Page> {
  const context = await browser.newContext({
    baseURL: url,
    viewport: { width: 1440, height: 900 },
    // Or the checker can measure a color halfway through its change.
    reducedMotion: "reduce",
  });
  return context.newPage();
}

/** The first admin, made through the setup screen and signed in. */
async function makeAdmin(page: Page, name = "asha", address = "/") {
  await page.goto(address);
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Make the first admin account" })).toBeVisible();
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Password", { exact: true }).fill(OWN);
  await page.getByLabel("Password again").fill(OWN);
  await page.getByRole("button", { name: "Make the account" }).click();
  await expect(banner(page)).toContainText(`${name}, admin`);
}

async function addPerson(page: Page, name: string, role: string, password = OTHER) {
  await page.goto("/account/users");
  await page.getByRole("button", { name: "Add user" }).click();
  const dialog = page.getByRole("dialog", { name: "Add a user" });
  await dialog.getByLabel("Name").fill(name);
  await dialog.getByRole("combobox", { name: "Role" }).click();
  await page.getByRole("option", { name: role }).click();
  await dialog.getByLabel("Password").fill(password);
  await dialog.getByRole("button", { name: "Add user" }).click();
  await expect(page.getByText(`${name} was added as ${role}.`)).toBeVisible();
}

test("first run: makes the first admin, and from then on everyone signs in", async ({
  browser,
  stack,
}) => {
  const page = await newComputer(browser, stack.url);
  await page.goto("/account/roles");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Faccount%2Froles$/);
  await expect(page.getByLabel("Name")).toBeFocused();
  await makeAdmin(page, "asha", "/account/roles");
  await expect(page).toHaveURL(`${stack.url}/account/roles`);
  await page.getByRole("button", { name: /Signed in as asha/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("status").filter({ hasText: "You are signed out." })).toBeVisible();
  await page.goBack().catch(() => {});
  await expect(page.getByLabel("Password")).toBeVisible();
});

test("sign-in: shows typed characters, Caps Lock, and the wait after too many tries", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in", exact: true }).first().click();
  const field = page.getByLabel("Password");
  await field.fill("not the password");
  await page.getByRole("button", { name: "Show characters" }).click();
  await expect(field).toHaveAttribute("type", "text");
  await page.getByRole("button", { name: "Hide characters" }).click();
  await field.evaluate((input) =>
    input.dispatchEvent(
      new KeyboardEvent("keyup", { key: "A", bubbles: true, modifierCapsLock: true }),
    ),
  );
  await expect(page.getByText("Caps Lock is on.")).toBeVisible();
  for (let i = 0; i < 5; i++) {
    await field.fill(`wrong ${i}`);
    await field.press("Enter");
    await expect(field).toHaveValue("");
    await expect(page.getByRole("alert")).toContainText("wasn't accepted");
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  }
  await signIn(page);
  await expect(page.getByRole("alert")).toContainText("Too many login tries. Wait 15 minutes");
  await checkAccessibility(page);
});

test("a session that ended goes back to the same page after a new sign-in", async ({
  page,
  stack,
}) => {
  await page.goto("/");
  await signIn(page);
  await page.getByRole("button", { name: /Signed in as/ }).click();
  await page.getByRole("menuitem", { name: "Where you’re signed in" }).click();
  await expect(page.getByText("This browser")).toBeVisible();
  await stack.command("expire");
  await page.getByRole("button", { name: /Signed in as/ }).click();
  await page.getByRole("menuitem", { name: "What each role can do" }).click();
  await expect(page.getByText(/Your session ended/)).toBeVisible();
  await expect(page).toHaveURL(/reason=ended.*next=%2Faccount%2Froles/);
  await signIn(page);
  await expect(page.getByRole("heading", { name: "What each role can do" })).toBeVisible();
});

test("never goes to another site after a sign-in", async ({ page, stack }) => {
  await page.goto("/sign-in?next=%2F%5Cevil.example");
  await signIn(page);
  await expect(banner(page)).toContainText("Owner, admin");
  await expect(page).toHaveURL(new RegExp(`^${stack.url}/(\\?symbol=.*)?$`));
});

test("a new person changes the temporary password, and sees what a viewer can't do", async ({
  browser,
  stack,
}) => {
  const admin = await newComputer(browser, stack.url);
  await makeAdmin(admin);
  await addPerson(admin, "vani", "viewer");
  await expect(admin.getByRole("row", { name: /vani/ })).toContainText("Temporary password");

  const vani = await newComputer(browser, stack.url);
  await vani.goto("/");
  await signIn(vani, "vani", OTHER);
  await expect(vani.getByRole("heading", { name: "Choose your own password" })).toBeVisible();
  await checkAccessibility(vani);
  const refused = await vani.request.get("/api/v1/paper/account");
  expect([refused.status(), (await refused.json()).error.code]).toEqual([403, "step_required"]);
  await vani.getByLabel("Temporary password").fill(OTHER);
  await vani.getByLabel("New password", { exact: true }).fill("password2026!");
  await vani.getByLabel("New password again").fill("password2026!");
  await vani.getByRole("button", { name: "Change password" }).click();
  await expect(vani.getByRole("alert")).toContainText("easy to guess");
  await vani.getByLabel("New password", { exact: true }).fill(OWN);
  await vani.getByLabel("New password again").fill(OWN);
  await vani.getByRole("button", { name: "Change password" }).click();

  await expect(banner(vani)).toContainText("vani, viewer");
  await expect(vani.getByRole("button", { name: "Stop trading" })).toBeDisabled();
  await vani.goto("/account/users");
  await expect(vani.getByText(/Managing users needs an admin/)).toBeVisible();
  expect((await vani.request.get("/api/v1/users")).status()).toBe(403);
  await vani.goto("/account/roles");
  await expect(vani.getByRole("columnheader", { name: /viewer/ })).toContainText("you");
});

test("an admin signs someone out, turns their account off and on, and gives a new password", async ({
  browser,
  stack,
}) => {
  const admin = await newComputer(browser, stack.url);
  await makeAdmin(admin);
  await addPerson(admin, "ravi", "trader");
  const ravi = await newComputer(browser, stack.url);
  await ravi.goto("/");
  await signIn(ravi, "ravi", OTHER);
  await ravi.getByLabel("Temporary password").fill(OTHER);
  await ravi.getByLabel("New password", { exact: true }).fill(OWN);
  await ravi.getByLabel("New password again").fill(OWN);
  await ravi.getByRole("button", { name: "Change password" }).click();
  await expect(banner(ravi)).toContainText("ravi, trader");

  await admin.reload();
  const row = admin.getByRole("row", { name: /ravi/ });
  const pick = async (item: string, confirm: string) => {
    await row.getByRole("button", { name: "More for ravi" }).click();
    await admin.getByRole("menuitem", { name: item }).click();
    await admin.getByRole("alertdialog").getByRole("button", { name: confirm }).click();
    await expect(admin.getByRole("alertdialog")).toHaveCount(0);
  };
  // A new role shows on a screen that is open already.
  await row.getByRole("button", { name: "Change ravi" }).click();
  await admin.getByRole("combobox", { name: "Role" }).click();
  await admin.getByRole("option", { name: "viewer" }).click();
  await admin.getByRole("button", { name: "Save" }).click();
  await expect(banner(ravi)).toContainText("ravi, viewer", { timeout: 15_000 });
  await pick("Sign out everywhere", "Sign out");
  await expect(ravi.getByText(/Your session ended/)).toBeVisible();
  await pick("Turn account off", "Turn off");
  await expect(row).toContainText("Turned off");
  await signIn(ravi, "ravi", OWN);
  await expect(ravi.getByRole("alert")).toContainText("turned off. Ask an admin");
  await pick("Turn account on", "Turn on");
  await signIn(ravi, "ravi", OWN);
  await expect(banner(ravi)).toContainText("ravi, viewer");
  await checkAccessibility(admin);

  // The last admin can't be removed.
  await admin.getByRole("button", { name: "Remove asha" }).click();
  await admin.getByRole("button", { name: "Remove user" }).click();
  await expect(admin.getByRole("alert")).toContainText("last admin");
});

test("two-step sign-in: set up, signed in with a code, then with a recovery code", async ({
  browser,
  stack,
}) => {
  const page = await newComputer(browser, stack.url);
  await makeAdmin(page);
  await page.goto("/account");
  await page.getByRole("button", { name: "Set up two-step sign-in" }).click();
  await expect(page.getByRole("img", { name: /QR code/ })).toBeVisible();
  await checkAccessibility(page);
  const secret = ((await page.locator("code").textContent()) ?? "").replaceAll(" ", "");
  await page.getByLabel("Code from the app").fill("000000");
  await expect(page.getByRole("alert")).toContainText("isn't right");
  await page.getByLabel("Code from the app").fill(codeFor(secret, -1));
  const codes = page.getByRole("region", { name: "Recovery codes" });
  await expect(codes.getByRole("listitem")).toHaveCount(10);
  const spare = (await codes.getByRole("listitem").first().textContent()) ?? "";
  await checkAccessibility(page);
  await codes.getByRole("button", { name: "I saved them" }).click();
  await expect(page.getByText("10 of 10 recovery codes are left.")).toBeVisible();

  const phone = await newComputer(browser, stack.url);
  await phone.goto("/");
  await signIn(phone, "asha", OWN);
  await expect(phone.getByRole("heading", { name: "Two-step sign-in" })).toBeVisible();
  expect((await phone.request.get("/api/v1/paper/account")).status()).toBe(401);
  // Also after a reload it still waits for the code.
  await phone.reload();
  await checkAccessibility(phone);
  await phone.getByLabel("Code from the app").fill(codeFor(secret));
  await expect(banner(phone)).toContainText("asha, admin");

  const third = await newComputer(browser, stack.url);
  await third.goto("/");
  await signIn(third, "asha", OWN);
  await third.getByRole("button", { name: /Use a recovery code/ }).click();
  await third.getByLabel("Recovery code").fill(spare);
  await third.getByRole("button", { name: "Continue" }).click();
  await expect(banner(third)).toContainText("asha, admin");

  await third.goto("/account/sessions");
  const browsers = third.getByRole("list", { name: "Signed-in browsers" }).getByRole("listitem");
  await expect(browsers).toHaveCount(3);
  await third.getByRole("button", { name: "Sign out everywhere else" }).click();
  await expect(third.getByText("2 other sessions ended.")).toBeVisible();
  await expect(phone.getByText(/Your session ended/)).toBeVisible();
  await expect(browsers).toHaveCount(1);
});

test.describe("when the workspace asks for two-step sign-in", () => {
  test.use({ settings: { TWO_STEP_REQUIRED: "everyone" } });

  test("nobody gets further without setting it up", async ({ browser, stack }) => {
    const page = await newComputer(browser, stack.url);
    await page.clock.install();
    await page.goto("/");
    await signIn(page);
    await page.getByLabel("Name").fill("asha");
    await page.getByLabel("Password", { exact: true }).fill(OWN);
    await page.getByLabel("Password again").fill(OWN);
    await page.getByRole("button", { name: "Make the account" }).click();
    await expect(page.getByText(/Your workspace asks for a code/)).toBeVisible();
    await page.getByRole("button", { name: "Set up two-step sign-in" }).click();
    const secret = ((await page.locator("code").textContent()) ?? "").replaceAll(" ", "");
    await page.getByLabel("Code from the app").fill(codeFor(secret));
    const codes = page.getByRole("region", { name: "Recovery codes" });
    await expect(codes.getByRole("listitem")).toHaveCount(10);
    // The app asks who is signed in every ten seconds, and the codes must outlast the answer. By the
    // second one, the page has drawn what follows from the first.
    for (let asked = 0; asked < 2; asked += 1) {
      const answer = page.waitForResponse((response) => response.url().endsWith("/api/v1/session"));
      await page.clock.fastForward("00:11");
      await (await answer).finished();
    }
    await expect(codes.getByRole("listitem")).toHaveCount(10);
    await codes.getByRole("button", { name: "I saved them" }).click();
    await expect(banner(page)).toContainText("asha, admin");
  });
});

test("warns before it signs out a screen that nobody uses, and then does", async ({
  page,
  stack,
}) => {
  await page.clock.install();
  // Calls sent while someone was at the screen, which count as use when the backend reads them.
  const inUse = new Set<Request>();
  page.on("request", (call) => {
    if (call.url().includes("/api/") && !call.headers()["x-user-idle"]) inUse.add(call);
  });
  page.on("response", (answer) => inUse.delete(answer.request()));
  page.on("requestfailed", (call) => inUse.delete(call));
  await page.goto("/");
  await signIn(page);
  await expect(banner(page)).toContainText("Owner, admin");
  const leave = async () => {
    // Away long enough that the page says so with each call, so none of them counts as use.
    await page.clock.fastForward("01:30");
    // One that is still on its way would arrive after the hour that passes here in an instant.
    await expect.poll(() => inUse.size, { message: "earlier calls are answered" }).toBe(0);
    await stack.command("idle");
    await page.clock.fastForward("58:00");
  };
  await leave();
  await expect(page.getByRole("alertdialog", { name: "Still there?" })).toBeVisible();
  await checkAccessibility(page);
  await page.getByRole("button", { name: "Stay signed in" }).click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
  await leave();
  await expect(page.getByRole("alertdialog", { name: "Still there?" })).toBeVisible();
  await stack.command("expire");
  await page.clock.fastForward("01:00");
  await expect(page.getByText(/Your session ended/)).toBeVisible();
});

test.describe("with no password and no account", () => {
  test.use({ settings: { HARNESS_PASSWORD: "" } });

  test("this computer is asked to make an account, and may go on without one", async ({
    browser,
    stack,
  }) => {
    const page = await newComputer(browser, stack.url);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Make the first admin account" })).toBeVisible();
    await expect(page).toHaveURL(`${stack.url}/setup`);
    await checkAccessibility(page);
    await page.getByRole("button", { name: "Continue without an account" }).click();
    await expect(banner(page)).toContainText("admin");
    await page.reload();
    await expect(banner(page)).toContainText("admin");
    await page.getByRole("button", { name: /Signed in as/ }).click();
    await page.getByRole("menuitem", { name: "Make the first admin" }).click();
    await expect(page.getByLabel("Password again")).toBeVisible();
  });

  test("another computer is told where to set it up, without a command or a setting", async ({
    browser,
    stack,
  }) => {
    const context = await browser.newContext({
      baseURL: stack.url,
      extraHTTPHeaders: { "X-Forwarded-For": "203.0.113.7" },
    });
    const page = await context.newPage();
    await page.goto("/");
    await expect(page.getByRole("heading", { name: /isn’t set up yet/ })).toBeVisible();
    await expect(page.getByText(/make the first admin account there/)).toBeVisible();
    await expect(page.locator("body")).not.toContainText(/HARNESS_|python/);
    await checkAccessibility(page);
  });
});

for (const theme of ["light", "dark"] as const) {
  for (const width of [1440, 390]) {
    test(`every page is accessible and fits: ${theme}, ${width} px`, async ({ browser, stack }) => {
      const context = await browser.newContext({
        baseURL: stack.url,
        colorScheme: theme,
        reducedMotion: "reduce",
        viewport: { width, height: 900 },
      });
      const page = await context.newPage();
      const check = async (name: string) => {
        await checkAccessibility(page);
        const sideways = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        expect(sideways, `${name} fits`).toBeLessThanOrEqual(0);
      };
      await page.goto("/");
      await check("landing");
      await page.getByRole("link", { name: "Sign in", exact: true }).first().click();
      await expect(page.getByLabel("Password")).toBeVisible();
      await check("sign-in");
      await signIn(page);
      await expect(page.getByLabel("Password again")).toBeVisible();
      await check("setup");
      await page.getByLabel("Name").fill("asha");
      await page.getByLabel("Password", { exact: true }).fill(OWN);
      await page.getByLabel("Password again").fill(OWN);
      await page.getByRole("button", { name: "Make the account" }).click();
      await expect(page.getByRole("button", { name: "Stop trading" })).toBeVisible();
      await page.getByRole("button", { name: /Signed in as asha/ }).click();
      await expect(page.getByRole("menuitem", { name: "Users" })).toBeVisible();
      await page.getByRole("menuitem", { name: "Settings & Account" }).click();
      for (const [path, text] of [
        ["/account", "Two-step sign-in"],
        ["/account/sessions", "This browser"],
        ["/account/users", "asha (you)"],
        ["/account/roles", "Place, change and cancel paper orders"],
      ] as const) {
        await page.goto(path);
        await expect(page.getByText(text).first()).toBeVisible();
        await check(path);
      }
      await page.goto("/account");
      await page.getByRole("button", { name: "Change password" }).click();
      await expect(page.getByLabel("Current password")).toBeFocused();
      await check("change password");
    });
  }
}

test("the owner password still has its place", async ({ page }) => {
  await page.goto("/account");
  await signIn(page, "", PASSWORD);
  await expect(page.getByText("You are using the owner password")).toBeVisible();
});
