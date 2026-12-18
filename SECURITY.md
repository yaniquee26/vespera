# Security

## Reporting a vulnerability in Vespera

Report it privately: on this repository's **Security** tab, choose **Report a vulnerability**.
If that button is not there, open an issue that only asks for a private contact, with no details
of the problem. Please do not describe a vulnerability in a public issue.

## What counts

- An API key or another secret written where Vespera says it never writes one: project files,
  the database, reports, `results.json`, JUnit or the console.
- Masking (`[masked]`, `[hidden: …]`) that lets through a value it is meant to hide.
- Vespera Studio answering another computer, or accepting a request from another site. It listens
  on 127.0.0.1 only and checks a per-process token, the Origin and Sec-Fetch-Site of every change.
- A scenario file or a bot's reply that makes Vespera run code, or write outside the project
  folder or the workspace.

## What does not

Weaknesses that Vespera finds in a bot are its findings, not vulnerabilities in Vespera. Test only
bots you own or have the owner's written permission to test.

## Supported versions

The latest release.
