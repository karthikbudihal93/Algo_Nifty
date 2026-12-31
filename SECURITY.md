# Security Policy

## Supported versions

Security reports should identify the affected branch or commit. The maintainer will determine which versions can receive fixes.

## Reporting a vulnerability

Please do not publish credentials, exploit details, account information, or sensitive logs in a public issue.

Use GitHub's private vulnerability reporting feature for this repository when available. If it is unavailable, contact the repository owner through their GitHub profile and request a private channel for the report.

Include:

- A concise description of the issue.
- The affected file, endpoint, or component.
- Reproduction steps that do not expose real credentials or customer data.
- The potential impact.
- A suggested mitigation, if known.

Please allow time for investigation and remediation before publicly disclosing a vulnerability.

## Credential handling

- Never commit Dhan client secrets, access tokens, API keys, passwords, private keys, or account data.
- Store local credentials outside version control.
- Treat any credential committed to Git as compromised. Revoke or rotate it, even if the file is later deleted.
- Do not attach unredacted logs or configuration files to issues or pull requests.

## Safe deployment

The application is intended to run locally by default. Do not expose the Flask development server directly to the public internet. For remote access, use a private network or VPN and a properly configured authenticated reverse proxy. Keep Flask debug mode disabled outside local development.
