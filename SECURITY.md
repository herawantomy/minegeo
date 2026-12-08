# Security policy

## Supported versions

Security fixes go into the latest 1.x release.

| Version | Supported |
|---|---|
| latest 1.x | yes |
| older | no, please upgrade |

## Reporting a vulnerability

**Please do not open a public issue for a security problem.** Report it privately through GitHub:
**Security → Report a vulnerability** on this repository. That opens a private advisory that only the
maintainer can see.

Please include the version, what an attacker could do, and the steps to reproduce it, using synthetic data
only. You can expect an acknowledgement within 7 days and a fix or a plan within 30 days. You will be credited
in the release notes unless you prefer not to be.

## What MineGeo does to limit risk

- The app listens on `127.0.0.1` only, makes no internet calls, serves files only from its own run folders
  (path traversal is tested), and stops after a period without use.
- Database access is read-only: `SELECT` statements and `readonly=True` connections. Database profiles and
  export mappings are user files and are never shipped in the package.
- No credentials are stored. SQL Server connections use Windows authentication.
- Inputs are never modified.

## Out of scope

- Problems that need an attacker who already controls the user's computer or account.
- Wrong results from wrong inputs or parameters. Please report those as ordinary bugs with a synthetic
  example.
