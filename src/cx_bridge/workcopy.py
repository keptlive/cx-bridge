"""Private per-job copies of a workspace, and the diffs they produce.

A copy holds the workspace's files but no history, remotes, or ignored files, and
withholds anything that looks like a credential. The baseline used for the diff
lives outside the copy, so the agent working in it cannot change what is compared.
"""
from fnmatch import fnmatch
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

from .inbox import BridgeError

MAX_FILE_BYTES = 20 * 1024 * 1024
BASE_TAG = "cx-base"
REVIEW_DIFF = "CX-REVIEW.diff"  # in the open: some agents may not read .git

# Left out of non-git workspaces, and never reported as an agent's change.
NOISE = (
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".gradle", "dist", "build", "target",
)
# In a git workspace .gitignore decides about these: they can also be names of source folders.
MAYBE_SOURCE = ("venv", "dist", "build", "target")
SECRET_NAMES = (
    ".env", ".env.*", "*.env", ".envrc", "*.key", "*.pem", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx", "*.ppk",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".netrc", "_netrc", ".npmrc", ".pypirc", ".pgpass", ".htpasswd",
    ".git-credentials", "credentials", "credentials.json", "credentials.*.json", "client_secret*.json",
    "service-account*.json", "service_account*.json", "secrets.json", "secrets.y*ml", "secrets.toml", "secret.json",
    "keystore.properties", "*.tfstate", "*.tfstate.*", "*.tfvars",
)
SECRET_DIRS = (".ssh", ".aws", ".gnupg", ".azure", ".kube", ".docker")
NOT_SECRET = ("*.example", "*.sample", "*.template", "*.dist", "*.pub")
SECRET_CONTENT = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?:\s|\\[nr])*(?:[A-Za-z-]+: [^\n]*\s+)*[A-Za-z0-9+/=]{40}"
    rb"|\bgh[pousr]_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{60,}\b|\bAKIA[0-9A-Z]{16}\b"
    rb"|\bsk-(?:ant-|proj-|svcacct-)[A-Za-z0-9_-]{40,}|\bxox[abprs]-[0-9]{6,}-[A-Za-z0-9-]{20,}|\bsk_live_[A-Za-z0-9]{20,}"
    rb"|\bAIza[0-9A-Za-z_-]{35}\b"
)


def withheld_name(relative):
    parts = relative.lower().split("/")
    if any(part in SECRET_DIRS for part in parts[:-1]):
        return True
    name = parts[-1]
    return not any(fnmatch(name, p) for p in NOT_SECRET) and any(fnmatch(name, p) for p in SECRET_NAMES)


def _git(args, *, cwd=None, git_dir=None, work_tree=None, index=None, check=True, isolated=True, **kwargs):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    if isolated:
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    for key, value in (("GIT_DIR", git_dir), ("GIT_WORK_TREE", work_tree), ("GIT_INDEX_FILE", index)):
        if value is not None:
            env[key] = str(value)
    command = ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", *args]
    try:
        result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, **kwargs)
    except FileNotFoundError as exc:
        raise BridgeError("Private copies need git on PATH") from exc
    if check and result.returncode:
        raise BridgeError(f"git {args[0]} failed while handling the private copy (exit {result.returncode})")
    return result


def _is_git(source):
    result = _git(["rev-parse", "--is-inside-work-tree"], cwd=source, check=False, isolated=False)
    if result.returncode == 0:
        return result.stdout.strip() == b"true"
    real = Path(source).resolve()
    if any((folder / ".git").exists() for folder in (real, *real.parents)):
        # Without git the ignore rules are unknown, and ignored files are often private.
        raise BridgeError("git cannot read this workspace's repository (check `git status` there), so no copy was made")
    return False


def _candidates(source, is_git):
    if is_git:
        listed = _git(["ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=source, isolated=False)
        yield from sorted({os.fsdecode(name) for name in listed.stdout.split(b"\0") if name})
        return
    for folder, dirs, files in os.walk(source):
        links = [d for d in dirs if Path(folder, d).is_symlink()]
        dirs[:] = sorted(d for d in dirs if d not in NOISE and d not in links)
        for name in sorted(files + links):
            yield Path(folder, name).relative_to(source).as_posix()


def _copy_files(source, destination, is_git):
    """Copy the workspace's own files; return what was left out and why."""
    skipped = []
    real_source = source.resolve()
    for relative in _candidates(source, is_git):
        origin, copy = source / relative, destination / relative
        if withheld_name(relative):
            skipped.append({"path": relative, "reason": "secret"})
            continue
        if origin.parent.resolve() != real_source / Path(relative).parent:
            # A tracked folder that is now a link: its files may lie outside the workspace.
            skipped.append({"path": relative, "reason": "link"})
            continue
        if origin.is_symlink():
            try:
                inside = origin.resolve().is_relative_to(real_source) and not os.path.isabs(os.readlink(origin))
            except (OSError, RuntimeError):
                inside = False
            if not inside:
                skipped.append({"path": relative, "reason": "link"})
                continue
            copy.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.symlink(os.readlink(origin), copy)
            except OSError:
                skipped.append({"path": relative, "reason": "link"})
            continue
        if not origin.is_file():  # deleted in the working tree, a submodule, or a socket
            continue
        try:
            if origin.stat().st_size > MAX_FILE_BYTES:
                skipped.append({"path": relative, "reason": "large"})
                continue
            data = origin.read_bytes()
        except OSError:
            skipped.append({"path": relative, "reason": "unreadable"})
            continue
        if SECRET_CONTENT.search(data):
            skipped.append({"path": relative, "reason": "secret"})
            continue
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(data)
        try:
            copy.chmod((origin.stat().st_mode & 0o777) | 0o600)
        except OSError:
            pass
    return skipped


def _quote(path):
    return b'"' + path.replace(b"\\", b"\\\\").replace(b'"', b'\\"').replace(b"\n", b"\\n") + b'"'


def _commit_stream(source, revisions, skipped):
    """A fast-import stream with one commit per revision and nothing else from the source history."""
    for number, (revision, tag) in enumerate(revisions, 1):
        message = f"State of {tag or 'HEAD'}".encode()
        yield b"commit refs/heads/main\nmark :%d\ncommitter cx-bridge <cx-bridge@localhost> 0 +0000\ndata %d\n%s\n" % (
            number, len(message), message)
        yield b"deleteall\n"
        entries = _git(["ls-tree", "-r", "-z", "-l", revision], cwd=source, isolated=False).stdout.split(b"\0")
        wanted = []
        for entry in entries:
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            mode, kind, sha, size = meta.split()
            name = os.fsdecode(path)
            if kind == b"blob" and name not in skipped and not withheld_name(name) and int(size) <= MAX_FILE_BYTES:
                wanted.append((mode, sha, path))
        blobs = _git(["cat-file", "--batch"], cwd=source, isolated=False, input=b"".join(s + b"\n" for _, s, _ in wanted)).stdout
        offset = 0
        for mode, sha, path in wanted:
            end = blobs.index(b"\n", offset)
            size = int(blobs[offset:end].split()[2])
            data = blobs[end + 1:end + 1 + size]
            offset = end + size + 2
            if not SECRET_CONTENT.search(data):
                yield b"M %s inline %s\ndata %d\n" % (mode, _quote(path), size) + data + b"\n"
        if tag:
            yield b"reset refs/tags/%s\nfrom :%d\n\n" % (tag.encode(), number)


def _seed_repository(source, copy, base, skipped):
    """Give the copy a one- or two-commit repository, so `git diff` works in it."""
    if _git(["rev-parse", "--verify", "-q", "HEAD^{commit}"], cwd=source, check=False, isolated=False).returncode:
        if base:
            raise BridgeError("This workspace has no commit to compare with the base ref")
        return
    revisions = [("HEAD", None)]
    if base:
        merge_base = _git(["merge-base", base, "HEAD"], cwd=source, check=False, isolated=False)
        if merge_base.returncode:
            raise BridgeError(f"Base ref {base!r} shares no history with HEAD")
        revisions.insert(0, (merge_base.stdout.decode().strip(), BASE_TAG))
    git_dir = copy / ".git"
    _git(["init", "-q", "-b", "main", str(copy)])
    _git(["fast-import", "--quiet"], git_dir=git_dir, input=b"".join(_commit_stream(source, revisions, skipped)))
    crlf = _git(["config", "core.autocrlf"], cwd=source, check=False, isolated=False).stdout.decode().strip()
    for key, value in (("core.fileMode", "false"), ("core.autocrlf", crlf or "false")):
        _git(["config", key, value], git_dir=git_dir)
    (git_dir / "info").mkdir(exist_ok=True)
    _git(["reset", "-q", "--mixed"], git_dir=git_dir, work_tree=copy, cwd=copy, check=False)


def _keeps_modes(folder):
    """Whether this file system stores the executable bit (Windows drives do not)."""
    probe = folder / ".cx-mode-probe"
    try:
        probe.write_bytes(b"")
        before = probe.stat().st_mode & 0o100
        probe.chmod(0o700 if not before else 0o600)
        return os.name != "nt" and (probe.stat().st_mode & 0o100) != before
    except OSError:
        return False
    finally:
        probe.unlink(missing_ok=True)


def snapshot(copy, first=False):
    """Record the copy's current files as a tree in the private baseline repository.

    The first snapshot takes everything, so later edits to tracked files show even in
    folders or under names that are otherwise ignored.
    """
    git_dir, work = Path(copy["git"]), Path(copy["path"])
    if not first:
        # A file deleted in one turn and created again in the next is still a known file.
        _git(["read-tree", "--reset", "-i", copy["base_tree"]], git_dir=git_dir, work_tree=work, cwd=work)
    _git(["add", "-A", *(["-f"] if first else []), "--", ".", ":(exclude).git"], git_dir=git_dir, work_tree=work, cwd=work)
    return _git(["write-tree"], git_dir=git_dir, work_tree=work, cwd=work).stdout.decode().strip()


def copy_path(source, folder):
    """The workspace inside a job's own folder. A drive root has no name of its own."""
    return Path(folder) / (Path(source).name or "workspace")


def create(source, folder, job_directory, base=None, review=False):
    """Copy `source` into `folder` for one job. Returns the record kept in job.json."""
    source, folder = Path(source), Path(folder)
    path = copy_path(source, folder)
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    path.mkdir()
    is_git = _is_git(source)
    skipped = _copy_files(source, path, is_git)
    if is_git:
        _seed_repository(source, path, base, {row["path"] for row in skipped})
    elif base:
        raise BridgeError("--base needs a git workspace")
    git_dir = Path(job_directory) / "baseline.git"
    _git(["init", "-q", "--bare", "-b", "main", str(git_dir)])
    for key, value in (("core.bare", "false"), ("core.fileMode", "true" if _keeps_modes(path) else "false"),
                       ("core.autocrlf", "false"), ("core.safecrlf", "false")):
        _git(["config", key, value], git_dir=git_dir)
    (git_dir / "info").mkdir(exist_ok=True)
    (git_dir / "info" / "exclude").write_text("".join(
        f"{name}/\n" for name in NOISE if not (is_git and name in MAYBE_SOURCE)) + "*.pyc\n", encoding="utf-8")
    copy = {"folder": str(folder), "path": str(path), "git": str(git_dir), "skipped": skipped}
    copy["base_tree"] = snapshot(copy, first=True)
    if review and (path / ".git").is_dir():
        _write_review_diff(copy, base)
    return copy


def _write_review_diff(copy, base):
    """Reviewers may have no git, or no permission to run commands, so give them the diff as a file."""
    path = Path(copy["path"])
    if base:
        before, after, store = BASE_TAG, "HEAD", path / ".git"
    else:
        # Untracked files belong in the review, so compare HEAD with the whole working copy. The copy's own
        # repository knows the line endings and modes that differ on disk only.
        before, store = "HEAD", path / ".git"
        index = store / "cx-review.index"
        shutil.copyfile(store / "index", index)
        _git(["add", "-A"], git_dir=store, work_tree=path, index=index, cwd=path)
        after = _git(["write-tree"], git_dir=store, index=index).stdout.decode().strip()
        index.unlink()
    diff = _git(["diff", "--no-renames", "--no-ext-diff", "--no-textconv", before, after], git_dir=store).stdout
    (path / REVIEW_DIFF).write_bytes(diff)
    with (path / ".git" / "info" / "exclude").open("a", encoding="utf-8") as stream:
        stream.write(f"/{REVIEW_DIFF}\n")


def _write_diff(copy, before, after, file, without=()):
    diff = _git(["diff-tree", "-r", "-p", "--binary", "--full-index", "--no-renames", "--no-ext-diff", "--no-textconv",
                 before, after, "--", ".", *(f":(exclude,literal){path}" for path in without)], git_dir=copy["git"]).stdout
    file.write_bytes(diff)


def collect(copy, turn_tree, directory):
    """Write changes.diff for this turn (and changes-total.diff when earlier turns also changed files)."""
    directory = Path(directory)
    after = snapshot(copy)
    listed = _git(["diff-tree", "-r", "-z", "--name-status", "--no-renames", turn_tree, after], git_dir=copy["git"]).stdout
    parts = [os.fsdecode(p) for p in listed.split(b"\0") if p]
    # A file that was held back still exists in the workspace, so a patch that adds it could not apply.
    held_back = {row["path"] for row in copy.get("skipped", [])}

    def is_held_back(path):
        return any(path == held or path.startswith(held + "/") for held in held_back)

    rows = [{"status": status, "path": path} for status, path in zip(parts[::2], parts[1::2])]
    changes = {
        "files": [row for row in rows if not is_held_back(row["path"])],
        "recreated": [row["path"] for row in rows if is_held_back(row["path"])],
        "diff": None,
        "total_diff": None,
    }
    if changes["files"]:
        _write_diff(copy, turn_tree, after, directory / "changes.diff", held_back)
        changes["diff"] = str(directory / "changes.diff")
    if turn_tree != copy["base_tree"] and after != copy["base_tree"]:
        _write_diff(copy, copy["base_tree"], after, directory / "changes-total.diff", held_back)
        if (directory / "changes-total.diff").stat().st_size:
            changes["total_diff"] = str(directory / "changes-total.diff")
    ignored = _git(["ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory"],
                   git_dir=copy["git"], work_tree=copy["path"], cwd=copy["path"], check=False).stdout
    changes["ignored"] = [os.fsdecode(p) for p in ignored.split(b"\0") if p and p != b".git/"][:50]
    return changes


def apply_command(source, diff):
    """The command that applies a diff to the real workspace, for a person or agent to run after review."""
    top = _git(["rev-parse", "--show-toplevel"], cwd=source, check=False, isolated=False)
    if top.returncode:
        return ["git", "-C", str(source), "apply", str(diff)]
    root = Path(os.fsdecode(top.stdout).rstrip("\r\n")).resolve()
    sub = Path(source).resolve().relative_to(root).as_posix()
    return ["git", "-C", str(root), "apply", *([] if sub == "." else [f"--directory={sub}"]), str(diff)]


def remove(copy):
    """Delete a job's copy. Its folder was created for that job alone."""
    folder = Path(copy["folder"])
    if folder.is_symlink() or not folder.is_dir():
        return False
    if os.name == "nt":
        # Git makes its object files read-only, and Windows does not delete such files.
        for directory, _, names in os.walk(folder):
            for name in names:
                file = os.path.join(directory, name)
                if not os.path.islink(file):
                    try:
                        os.chmod(file, stat.S_IWRITE)
                    except OSError:
                        pass
    shutil.rmtree(folder, ignore_errors=True)
    return not folder.exists()
