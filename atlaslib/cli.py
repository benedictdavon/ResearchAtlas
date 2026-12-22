"""ResearchAtlas CLI: mine agent transcripts into a verified research knowledge base.

Subcommands (see docs/cli.md):
  init      create a config.toml in the atlas home from the bundled template
  extract   condensed per-session markdown + sessions.jsonl + per-session path hits
  import-copilot  receive a selective PC chat archive; optionally run extract
  paths     aggregate path hits into paths.jsonl and verify each path (timeout-guarded)
  refresh   run extract + paths, then report sessions to review (new or changed since review), atlas
            feedback in them, broken cited paths and new uncited paths. Writes no review state
  mark-reviewed  record sessions as covered by knowledge/ in the review ledger (D25)
  instructions  review historical excerpts or opt-in current standing guidance from indexed user messages
  tool-result retrieve one exact Codex or Claude Code tool result and earlier dependencies
  observations incrementally update, read or search compact project-scoped tool observations (D43)
  facts     record and query cited project facts by effective time and knowledge time (D46)
  retrieve  combine verified project evidence from selected retrieval strategies (D47)
  read      print one condensed session without routine steps, or only what a review has not covered (D58)
  check-claims  fill in path statuses and check citations in a claims file (D59)
  find      search knowledge/ (by section), paths.jsonl and condensed sessions
  state     check the working-memory pages (CURRENT_STATE.md, handovers/); read-only (D33)

Stdlib only; Python 3.11+. The atlas home holds config.toml, work/ and the knowledge base: $RESEARCHATLAS_HOME,
else the source checkout when run from one, else ~/.researchatlas.
"""

import argparse
import sys
from importlib import resources
from pathlib import Path

from atlaslib import __version__, temporal
from atlaslib.claims import cmd_check_claims
from atlaslib.copilot_import import cmd_import_copilot
from atlaslib.core import HOME_ENV, ConfigError, default_home, load_config
from atlaslib.extract import cmd_extract
from atlaslib.find import cmd_find
from atlaslib.instructions import cmd_instructions
from atlaslib.observations import MAX_SEARCH_LIMIT, cmd_observations
from atlaslib.paths import cmd_paths
from atlaslib.publication import access
from atlaslib.reading import cmd_read
from atlaslib.refresh import cmd_refresh
from atlaslib.retrieval import DEFAULT_BUDGET, MAX_BUDGET, MIN_BUDGET, cmd_retrieve
from atlaslib.review import cmd_mark_reviewed
from atlaslib.state import cmd_state
from atlaslib.tool_results import DEFAULT_OUTPUT_BUDGET, MAX_OUTPUT_BUDGET, cmd_tool_result


def cmd_init(args):
    """Copy the bundled config template into the atlas home; never overwrite an existing config."""
    home = Path(args.home).expanduser() if args.home else default_home()
    dest = home / "config.toml"
    if dest.exists():
        print(f"{dest} already exists; leaving it unchanged.")
        return 0
    home.mkdir(parents=True, exist_ok=True)
    dest.write_text(resources.files("atlaslib").joinpath("config.example.toml").read_text())
    print(f"Wrote {dest}. Edit its source and project paths, then run `researchatlas refresh`.")
    if home.resolve() != default_home().resolve():
        print(f"This is not the default home: set {HOME_ENV}={home} or pass --config {dest}.")
    return 0


def utf8_output():
    """Write stdout and stderr as UTF-8 (D37). A console already gets Unicode; a pipe or file on Windows would
    otherwise use the ANSI code page and fail on characters such as ✓."""
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if enc != "utf8" and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            except (OSError, ValueError):
                pass


def main(argv=None):
    utf8_output()
    ap = argparse.ArgumentParser(prog="researchatlas", description=__doc__.splitlines()[0])
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("--config", help="path to config.toml (default: <atlas home>/config.toml)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="create config.toml in the atlas home from the bundled template")
    p.add_argument("--home", help="folder to initialise (default: the atlas home)")

    p = sub.add_parser("extract", help="condense transcripts into work/<project>/sessions/")
    p.add_argument("--force", action="store_true", help="re-extract even if raw file is unchanged")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("import-copilot", help="import selected PC Copilot logs into the workspace mirror")
    p.add_argument("archive", help="ZIP produced by tools/copilot_sync.py")
    p.add_argument("--extract", action="store_true", help="also condense/index sessions after importing")
    p.set_defaults(func=cmd_import_copilot)

    p = sub.add_parser("paths", help="aggregate and verify harvested paths into paths.jsonl")
    p.add_argument("--no-verify", action="store_true", help="re-aggregate only; keep the previous verification fields")
    p.set_defaults(func=cmd_paths)

    p = sub.add_parser(
        "refresh",
        help="run extract + paths, then report sessions to review, broken cited paths, "
        "and new uncited paths (docs/cli.md, refresh); writes no review state",
    )
    p.add_argument("--no-verify-cited", action="store_true", help="skip re-verifying paths cited in knowledge/*.md")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="accepted for old instructions; refresh never records sessions as reviewed (D25)",
    )
    p.set_defaults(func=cmd_refresh)

    p = sub.add_parser("mark-reviewed", help="record sessions as covered by knowledge/ (review ledger, D25)")
    p.add_argument("ids", nargs="*", help="session ids: <source>:<id prefix> or a bare id prefix")
    p.add_argument(
        "--report",
        help="refresh report: mark the sessions it lists (or only the given ids) at the "
        "content it listed; sessions that changed since stay pending",
    )
    p.add_argument("--note", default="", help="short note stored with each row (e.g. the update it went into)")
    p.set_defaults(func=cmd_mark_reviewed)

    p = sub.add_parser("instructions", help="review historical excerpts or standing guidance (D41, D44)")
    p.add_argument("--budget", type=int, default=10000, help="UTF-8 output bytes including citations (default 10000)")
    p.add_argument(
        "--standing",
        action="store_true",
        help="show declared current project guidance, tentative candidates, conflicts and change history (D44)",
    )
    p.set_defaults(func=cmd_instructions)

    p = sub.add_parser(
        "tool-result",
        help="retrieve one exact Codex or Claude Code tool result from current project-indexed sessions (D42)",
    )
    p.add_argument("--call-id", required=True, help="exact provider tool call id")
    p.add_argument(
        "--budget",
        type=int,
        default=DEFAULT_OUTPUT_BUDGET,
        help=f"maximum UTF-8 JSON output bytes (default {DEFAULT_OUTPUT_BUDGET}, max {MAX_OUTPUT_BUDGET})",
    )
    p.set_defaults(func=cmd_tool_result)

    p = sub.add_parser("observations", help="update, read or search compact project-scoped tool observations (D43)")
    observation_sub = p.add_subparsers(dest="observation_mode", required=True)
    observation_sub.add_parser("update", help="refresh the body-free observation index")
    p = observation_sub.add_parser("read", help="show recent compact observations with D42 source references")
    p.add_argument("--limit", type=int, default=10, help=f"observations shown (1–{MAX_SEARCH_LIMIT}, default 10)")
    p = observation_sub.add_parser("search", help="discover actions by task words without showing transcript bodies")
    p.add_argument("query", nargs="+", help="search words; matching transcript text is read transiently")
    p.add_argument("--limit", type=int, default=10, help=f"matches shown (1–{MAX_SEARCH_LIMIT}, default 10)")
    for p in observation_sub.choices.values():
        p.set_defaults(func=cmd_observations)

    p = sub.add_parser("facts", help="record and query source-linked temporal facts (D46)")
    facts_sub = p.add_subparsers(dest="facts_action", required=True)

    p = facts_sub.add_parser("query", help="ask what held at an instant and what was known then")
    p.add_argument("--as-of", required=True, help="effective-time instant, with seconds and timezone")
    p.add_argument(
        "--known-at",
        help="knowledge-time cutoff; defaults to --as-of to show what was known then",
    )
    p.add_argument("--subject", help="exact fact subject")
    p.add_argument("--predicate", help="exact fact predicate")
    p.add_argument("--task", help="exact task scope (omitted means project scope)")
    p.add_argument("--branch", help="exact branch scope (omitted means project scope)")
    p.add_argument(
        "--budget",
        type=int,
        default=16_000,
        help=f"maximum UTF-8 JSON output bytes including citations ({temporal.MIN_OUTPUT_BUDGET}-"
        f"{temporal.MAX_OUTPUT_BUDGET}, default 16000)",
    )

    p = facts_sub.add_parser("record", help="record one manually reviewed, cited assertion")
    p.add_argument("--id", required=True, help="stable event id")
    p.add_argument("--subject", required=True)
    p.add_argument("--predicate", required=True)
    p.add_argument("--value", required=True)
    p.add_argument("--recorded-at", required=True, help="when this assertion was recorded")
    p.add_argument("--valid-from", required=True, help="inclusive effective start")
    p.add_argument("--valid-until", help="exclusive effective end; omitted means open-ended")
    p.add_argument("--evidence-id", required=True, help="stable identity for the source evidence")
    p.add_argument("--citation", required=True, help="bracketed file or indexed user-section citation")
    p.add_argument("--task", help="task scope; omitted means project scope")
    p.add_argument("--branch", help="branch scope; omitted means project scope")
    p.add_argument(
        "--supersedes",
        action="append",
        default=[],
        metavar="FACT_ID",
        help="explicitly correct a prior fact; repeat to supersede multiple facts",
    )

    p = facts_sub.add_parser("retract", help="record a cited withdrawal without deleting history")
    p.add_argument("--id", required=True, help="stable event id")
    p.add_argument("--target", required=True, help="fact id to withdraw")
    p.add_argument("--recorded-at", required=True, help="when the withdrawal was recorded")
    p.add_argument("--effective-at", required=True, help="inclusive effective withdrawal time")
    p.add_argument("--evidence-id", required=True, help="stable identity for the source evidence")
    p.add_argument("--citation", required=True, help="bracketed file or indexed user-section citation")
    p.add_argument("--task", help="task scope; must match the target")
    p.add_argument("--branch", help="branch scope; must match the target")

    for p in facts_sub.choices.values():
        p.set_defaults(func=temporal.cmd_facts)

    p = sub.add_parser("retrieve", help="combine lexical and precise source-checked retrieval strategies (D47)")
    p.add_argument("query", nargs="+", help="search terms")
    p.add_argument(
        "--strategy",
        choices=("knowledge", "sessions", "observations", "facts"),
        action="append",
        help="strategy to run; repeat to compare or combine (default: knowledge and sessions)",
    )
    p.add_argument(
        "--include-tools",
        action="store_true",
        help="also search D43 action and result observations, then verify each hit with D42",
    )
    p.add_argument(
        "--budget",
        type=int,
        default=DEFAULT_BUDGET,
        help=f"global UTF-8 JSON output limit, including metadata and citations ({MIN_BUDGET}-{MAX_BUDGET}, "
        f"default {DEFAULT_BUDGET})",
    )
    p.add_argument("--as-of", help="effective-time query for the facts strategy; requires explicit timezone")
    p.add_argument("--known-at", help="knowledge-time cutoff for facts; defaults to --as-of")
    p.add_argument("--task", help="exact task scope for facts")
    p.add_argument("--branch", help="exact branch scope for facts")
    p.set_defaults(func=cmd_retrieve)

    p = sub.add_parser("read", help="print one condensed session, by default without its routine steps (D58)")
    p.add_argument("session", help="<source>:<id prefix> or a bare id prefix")
    p.add_argument("--full", action="store_true", help="keep every step")
    p.add_argument("--new", action="store_true", help="only what was added since the session was marked reviewed")
    p.add_argument("--part", type=int, metavar="N", help="one part of a long session, about 28,000 characters")
    p.add_argument("--parts", action="store_true", help="list the file parts (offset, limit) that cover the session")
    p.add_argument("--lines", metavar="FIRST-LAST", help="print these lines of the condensed file unchanged")
    p.set_defaults(func=cmd_read)

    p = sub.add_parser("check-claims", help="fill in path statuses and check the citations of one claims file (D59)")
    p.add_argument("file", help="claims file written by an extraction worker")
    p.set_defaults(func=cmd_check_claims)

    p = sub.add_parser("find", help="search knowledge/, paths.jsonl and condensed sessions (docs/cli.md, find)")
    p.add_argument(
        "term",
        nargs="+",
        help="words; all must occur in one knowledge section, path or session message (case-insensitive; see --ranked)",
    )
    p.add_argument(
        "--limit", type=int, default=10, help="results shown per group: sections, paths, session files (default 10)"
    )
    p.add_argument(
        "--per-session",
        type=int,
        default=1,
        metavar="N",
        help="matching messages shown per session file (default 1)",
    )
    p.add_argument(
        "--ranked",
        action="store_true",
        help="experimental: rank knowledge sections and session messages by BM25 and drop the all-words rule "
        "for them; paths still need every word (docs/cli.md, find; D30)",
    )
    p.add_argument(
        "--current",
        action="store_true",
        help="experimental: show only decisions explicitly labelled Current in knowledge/*.md; conflicts and "
        "matches that rely on historical lines are reported separately (docs/cli.md, find --current; D34)",
    )
    p.add_argument(
        "--open", action="store_true", help="expand the first matching knowledge section (up to 2000 characters)"
    )
    p.set_defaults(func=cmd_find)

    p = sub.add_parser(
        "state", help="check CURRENT_STATE.md and handovers/ in knowledge/ and print warnings; read-only (D33)"
    )
    p.add_argument("--check", action="store_true", help="exit 1 when there are warnings")
    p.add_argument(
        "--brief", action="store_true", help="print only revision, warnings and liveness notes after reading the pages"
    )
    p.add_argument("--verify-evidence", action="store_true", help="check pinned small artifacts under project roots")
    p.set_defaults(func=cmd_state)

    args = ap.parse_args(argv)
    if args.cmd == "init":
        return cmd_init(args)
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"researchatlas: {exc}", file=sys.stderr)
        return 2
    try:
        if args.cmd in {
            "extract",
            "paths",
            "refresh",
            "mark-reviewed",
            "find",
            "read",
            "check-claims",
            "instructions",
            "observations",
        }:
            with access(
                cfg["project"]["work_dir"], write=args.cmd not in {"find", "read", "check-claims", "instructions"}
            ):
                return args.func(cfg, args) or 0
        return args.func(cfg, args) or 0
    except (OSError, ValueError) as exc:
        print(f"INCOMPLETE {args.cmd}: {exc}", file=sys.stderr)
        return 1
