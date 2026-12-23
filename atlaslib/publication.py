"""D38. One local writer, staged file pairs, rollback until the journal is removed.

All paths in the journal are relative to the generated work directory. Only
changed outputs are moved. The old layout and paths in review reports survive.
"""

import json
import os
import shutil
from contextlib import contextmanager
from pathlib import Path


class PublicationUnavailable(OSError):
    """A cooperating reader must wait for a writer or a recovery pass."""


@contextmanager
def access(work, write):
    """OS locks disappear on process exit. Never break another writer's lock."""
    lock = work / ".atlas.lock"
    if not write and not work.is_dir():
        yield
        return
    if write:
        work.mkdir(parents=True, exist_ok=True)
    with lock.open("a+b" if write or not lock.exists() else "rb") as fh:
        fh.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK if write else msvcrt.LK_NBRLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except OSError as exc:
            raise PublicationUnavailable("atlas work directory busy; retry after the other command finishes") from exc
        if (work / ".publishing").exists():
            if not write:
                raise PublicationUnavailable("interrupted publication; run extract to recover")
            rollback(work)
        yield


def _target(work, name):
    rel = Path(name)
    if not (
        rel.as_posix() in {"sessions.jsonl", "unselected.jsonl", "departed.jsonl", ".paths-dirty"}
        or (len(rel.parts) == 2 and (rel.parts[0], rel.suffix) in {("sessions", ".md"), ("pathhits", ".json")})
    ):
        raise OSError("invalid publication journal path")
    if (work / rel).parent.is_symlink():
        raise OSError("generated output folder must not be a symlink")
    return rel


def rollback(work):
    """Idempotent even if interrupted part way through rollback."""
    journal = work / ".publishing"
    entries = json.loads(journal.read_text(encoding="utf-8"))
    for name, existed in reversed(entries):
        rel = _target(work, name)
        backup = work / ".publish-old" / rel
        if backup.is_file():
            os.replace(backup, work / rel)
        elif not existed:
            (work / rel).unlink(missing_ok=True)
    journal.unlink()


def clean_stage(work):
    for child in (".publish-old", ".publish-new"):
        folder = work / child
        if folder.exists():
            # Only remove the two reserved generated directories under this work root.
            if folder.is_symlink() or folder.resolve().parent != work.resolve():
                raise OSError("refusing to clean redirected staging directory")
            shutil.rmtree(folder)


@contextmanager
def staging(work):
    if (work / ".publishing").exists():
        rollback(work)
    clean_stage(work)
    stage = work / ".publish-new"
    for sub in ("sessions", "pathhits"):
        (stage / sub).mkdir(parents=True)
        (work / ".publish-old" / sub).mkdir(parents=True)
    try:
        yield stage
    finally:
        if not (work / ".publishing").exists():
            clean_stage(work)


def publish(work, stage, rows, changed):
    """Install only complete staged pairs. Obsolete files participate in rollback."""
    updates = []
    for folder, ext, expected in (
        ("sessions", ".md", {Path(r["condensed_path"]).name for r in rows if r["condensed_path"]}),
        ("pathhits", ".json", {f"{r['source']}_{r['short_id']}.json" for r in rows}),
    ):
        for p in (work / folder).glob("*" + ext):
            if p.name not in expected:
                updates.append(p.relative_to(work))
        for p in (stage / folder).glob("*" + ext):
            if p.name in expected:
                updates.append(p.relative_to(stage))
    if changed or updates:
        (stage / ".paths-dirty").touch()
        updates.append(Path(".paths-dirty"))
    updates.extend([Path("unselected.jsonl"), Path("departed.jsonl"), Path("sessions.jsonl")])
    entries = [(rel.as_posix(), (work / rel).exists()) for rel in updates]
    for name, _ in entries:
        _target(work, name)
    journal = work / ".publishing"
    tmp = stage / "plan"
    tmp.write_text(json.dumps(entries), encoding="utf-8")
    os.replace(tmp, journal)
    try:
        for rel, (_, existed) in zip(updates, entries, strict=True):
            if existed:
                os.replace(work / rel, work / ".publish-old" / rel)
            if (stage / rel).exists():
                os.replace(stage / rel, work / rel)
        journal.unlink()
    except BaseException:
        rollback(work)
        raise
