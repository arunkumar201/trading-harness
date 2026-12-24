# Licenses and known holes

`.github/workflows/supply-chain.yml` checks this on every pull request that changes a lock file or
`vendor/`, and once a week. The rules are in `infra/supply-chain/policy.toml`.

## What a dependency may be

| License | Answer |
|---|---|
| MIT, BSD-2-Clause, BSD-3-Clause, Apache-2.0, ISC, PSF-2.0, Unlicense, 0BSD | Yes |
| MPL-2.0 | Yes, as an unchanged dependency |
| AGPL, GPL, SSPL, BUSL | No |
| LGPL | The owner decides |
| Anything else, or not known | No, until there is an exception |

A known hole of severity HIGH or above fails the build. So does an advisory with no score.

## Containers

`check_deps.py` reads the lock files, not the images. Check the license of an image by hand before you pin it.

The store in the container `redis` is Valkey, BSD-3-Clause, and its image is pinned by version and digest. Don't
go back to a Redis image of 7.4 or newer: its licenses are RSAL, SSPL and, from 8.0, AGPL. The Python client
`redis` is MIT and stays.

## What may be copied

MIT, BSD and Apache-2.0 only, with their notices. Copy nothing from AGPL, GPL or LGPL projects. A
project under such a license runs as its own service.

## How to record a copy

1. Put it in `vendor/<project>/` with its `LICENSE` and `NOTICE`.
2. Add `vendor/<project>/SOURCE.md`. A listed folder ends with `/` and stands for all in it.

   ```markdown
   License: MIT
   Source: https://github.com/owner/project
   Commit: `the full 40 character commit`

   ## Files
   - `src/thing.py`
   ```

3. Add its row to `vendor/README.md`, with what we changed.

## An exception

Add it to `policy.toml` with an id (an advisory such as `GHSA-...`, or `name@version` for a license),
a reason and an end date. The build fails after that date. The pull request is where it is approved.

## Run it here

Install [OSV-Scanner](https://google.github.io/osv-scanner/installation/) 2.8.1, then:

```bash
python3 infra/supply-chain/check_vendor.py
python3 infra/supply-chain/check_deps.py
```

The second sends package names and versions to osv.dev and deps.dev.
