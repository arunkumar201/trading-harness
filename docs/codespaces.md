# Open it in a codespace

A codespace is a computer at GitHub that you use in the browser. It builds and starts the whole app by itself, on made-up sample prices and with no keys. You need a GitHub account.

## Start it

1. Press **Open in GitHub Codespaces** in the [README](../README.md), then the green button. The smallest machine, with 2 cores, 8 GB of memory and 32 GB of storage, is enough.
2. Wait. The first start builds everything and takes several minutes.
3. The page `open-the-app.md` opens with the link and the password. Copy the password, and press the link.
4. Paste the password, leave the name empty, and sign in.

The app may also open by itself when it is ready. If the browser blocks that, use the link.

The forecasts come about 10 minutes later: the app makes its sample models first. It works meanwhile.

## If something is missing

- **The page did not open.** It is in the folder `data`, in the file list. The password is also in `.env`, after `HARNESS_PASSWORD=`.
- **The link says that the page isn't working.** The app is still starting. Wait a minute and reload.
- **You want the link again.** Open the menu, then View > Terminal, then the **Ports** tab, and press the address next to "Open the app".
- **It still doesn't start.** Run `scripts/codespaces.sh` in the terminal. It is safe to repeat, and says what is wrong.

## Stop it

Closing the browser tab does not stop it. Open [github.com/codespaces](https://github.com/codespaces), press **...** next to the codespace, then **Stop codespace**. While it runs it uses the free hours of your account, two core hours for each hour on 2 cores, and it stops by itself after 30 minutes without use, unless you changed that in GitHub's settings.

To go on later, press its name on the same page. The app starts again in about a minute, with your data and the same password. A stopped codespace still uses storage: the app takes about 10 GB, and GitHub counts its own files on top. So delete the codespace there when you no longer need it. That also deletes the data in the app, and GitHub does it by itself after 30 days without use, unless you changed that. See [GitHub's page about billing](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces).

## Who can open it

Only you, signed in to GitHub. Leave port 3100 on **Private** in the Ports tab. No other port is forwarded.

A new codespace has `MARKET_PROVIDER=synthetic` in `.env`. Change it and run `scripts/start.sh` for real stocks, which have no prices until you load them. A later start keeps your choice.

`scripts/codespaces.sh` adds the codespace's own address to `CORS_ORIGINS` in `.env` on each start, because the API refuses a sign-in from an address that it doesn't know. It adds `https://localhost:3100` too, in case GitHub's port forwarding puts that in its place.
