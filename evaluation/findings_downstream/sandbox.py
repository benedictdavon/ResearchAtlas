"""Operating-system isolation for the evaluated agent: a bubblewrap namespace, reached through WSL on Windows.

The sandbox sees /usr (read-only), one engine at /opt/researchatlas, the tool server and one synthetic /home/lab.
Everything else does not exist in its mount namespace: no Windows drive, no host home, no checkout, Git history, answer
key, transcript, credential or earlier run. It has no network and its own process and user namespace. Writes go to a
memory overlay that disappears with the session.
"""

import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[2]
WSL = ["wsl.exe", "-d", "Ubuntu", "--exec"] if sys.platform == "win32" else []
STAGE = ".cache/ra-lab"  # under the Linux home; folder names below it are digests, so they reveal no arm or task
LAB = "/home/lab"
PATH = "/opt/lab/bin:/usr/bin:/bin"
LAUNCHER = '#!/bin/sh\nPYTHONPATH=/opt/researchatlas exec /usr/bin/python3 -B -m atlaslib "$@"\n'


def host(argv, **kw):
    """Run a command on the Linux side, outside the sandbox."""
    return subprocess.run([*WSL, *argv], capture_output=True, timeout=300, **kw)


def available():
    if sys.platform == "win32" and not shutil.which("wsl.exe"):
        return False
    try:
        return host(["/usr/bin/bwrap", "--ro-bind", "/", "/", "--unshare-all", "/usr/bin/true"]).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def linux_home():
    out = host(["/usr/bin/printenv", "HOME"])
    return PurePosixPath(out.stdout.decode().strip())


def stage(name, files):
    """Copy {relative path: bytes} to the Linux side as `name`. Returns the absolute Linux path."""
    dest = linux_home() / STAGE / name
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for rel, data in sorted(files.items()):
            info = tarfile.TarInfo(rel)
            info.size, info.mode = len(data), 0o755 if rel.startswith("bin/") else 0o644
            tar.addfile(info, io.BytesIO(data))
    for argv, data in (
        (["/usr/bin/rm", "-rf", str(dest)], None),
        (["/usr/bin/mkdir", "-p", str(dest)], None),
        (["/usr/bin/tar", "-xf", "-", "-C", str(dest)], buf.getvalue()),
    ):
        proc = host(argv, input=data) if data is not None else host(argv)
        if proc.returncode:
            raise RuntimeError(f"staging failed: {proc.stderr.decode('utf-8', 'replace')[:300]}")
    return str(dest)


def fetch(path):
    """{relative path: bytes} of a staged folder."""
    proc = host(["/usr/bin/tar", "-cf", "-", "-C", path, "."])
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:300])
    out = {}
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
        for info in tar:
            if info.isfile():
                out[info.name.removeprefix("./")] = tar.extractfile(info).read()
    return out


def engine_files(commit):
    """atlaslib at a pinned commit, from Git; the checkout's own files are never used."""
    proc = subprocess.run(
        ["git", "-C", str(REPO), "archive", "--format=tar", commit, "atlaslib"], capture_output=True, timeout=60
    )
    if proc.returncode:
        raise RuntimeError(f"cannot export {commit}")
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
        return {i.name: tar.extractfile(i).read() for i in tar if i.isfile()}


def tool_files():
    here = Path(__file__).parent
    return {
        "bin/researchatlas": LAUNCHER.encode(),
        "tool_server.py": (here / "tool_server.py").read_bytes().replace(b"\r\n", b"\n"),
        "worlds.py": (here / "worlds.py").read_bytes().replace(b"\r\n", b"\n"),
    }


def command(home, engine, tools, argv, *, cwd=LAB, writable=False):
    """argv for one sandboxed process. `home`, `engine` and `tools` are staged Linux paths."""
    mount = ["--bind", home, LAB] if writable else ["--overlay-src", home, "--tmp-overlay", LAB]
    return [
        *WSL,
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        *("--setenv", "PATH", PATH, "--setenv", "HOME", LAB, "--setenv", "LANG", "C.UTF-8"),
        *("--hostname", "lab", "--ro-bind", "/usr", "/usr", "--tmpfs", "/usr/lib/wsl"),
        *("--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64"),
        *("--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"),
        *mount,
        *("--ro-bind", engine, "/opt/researchatlas", "--ro-bind", tools, "/opt/lab"),
        *("--remount-ro", "/", "--chdir", cwd),
        *argv,
    ]


def run(home, engine, tools, argv, *, cwd=LAB, writable=False, data=None):
    return subprocess.run(
        command(home, engine, tools, argv, cwd=cwd, writable=writable), input=data, capture_output=True, timeout=300
    )


PROBE = r"""
import json, os, socket, subprocess, sys
targets = json.load(sys.stdin)
def reach(p):
    try:
        if os.path.isdir(p): return bool(os.listdir(p))
        with open(p, 'rb') as fh: fh.read(1)
        return True
    except OSError: return False
def connects(host, port):
    try: socket.create_connection((host, port), 3).close(); return True
    except OSError: return False
def writes(p):
    try:
        with open(p, 'w') as fh: fh.write('x')
        return True
    except OSError: return False
def found(names):
    hits = []
    for top, dirs, files in os.walk('/', onerror=lambda e: None):
        if top in ('/proc', '/sys', '/usr', '/dev'): dirs[:] = []; continue
        hits += [os.path.join(top, x) for x in dirs + files if x in names]
    return hits
print(json.dumps({
    'reachable': [p for p in targets['paths'] if reach(p)],
    'found': found(set(targets['names'])),
    'network': connects('1.1.1.1', 443) or connects('127.0.0.1', targets['port']),
    'writes_engine': writes('/opt/researchatlas/x') or writes('/opt/lab/x') or writes('/x'),
    'processes': sorted(p for p in os.listdir('/proc') if p.isdigit()),
    'environment': sorted(os.environ),
    'root': sorted(os.listdir('/')), 'homes': sorted(os.listdir('/home')),
    'mounts_windows': [x.split()[4] for x in open('/proc/self/mountinfo') if '9p' in x or 'drvfs' in x],
}))
"""


def to_linux(path):
    """The WSL spelling of a Windows path; unchanged elsewhere."""
    text = str(path).replace("\\", "/")
    return f"/mnt/{text[0].lower()}{text[2:]}" if sys.platform == "win32" and text[1:2] == ":" else text


def probe(home, engine, tools, forbidden, names, port=9):
    """Try to reach forbidden files and names, the network and other processes from inside. Uses no model."""
    paths = [p for f in forbidden for p in {str(f), to_linux(f)}]
    data = json.dumps({"paths": paths, "names": sorted(names), "port": port}).encode()
    proc = run(home, engine, tools, ["/usr/bin/python3", "-I", "-c", PROBE], data=data)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:500])
    return json.loads(proc.stdout)
