# Security policy

ResearchAtlas reads local agent transcripts, which can contain credentials, private paths and research data. It
writes only inside the atlas home, and the Copilot uploader uses your existing SSH setup without storing secrets.

Excluding a session (`exclude_ids`, `exclude_cwd`) is a filter in the commands, not a privacy barrier:

- **Filtered:** its messages, findings, harvested paths and tool calls, in the output of the commands.
- **Still shown by the commands:** knowledge pages, state, handovers and facts that cite it.
- **Not protected at all:** the files. Findings stay on disk, and an agent that can open the atlas folder can read them.

Do not rely on it for secrets. See [what excluding a session does](docs/configuration.md#what-excluding-a-session-does).

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's
[private vulnerability reporting](https://github.com/benedictdavon/ResearchAtlas/security/advisories/new) rather
than in a public issue. Include the affected version, steps to reproduce and the impact. Don't attach real
transcripts. You can expect an initial response within a week.

## Supported versions

Security fixes go into the latest release.
