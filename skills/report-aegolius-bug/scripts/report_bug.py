"""File a defect in an Aegolius Labs product on that product's issue tracker.

The person decides once per computer whether agents may post these reports.
This script holds that decision, refuses text that would identify the person's
own project, looks for an existing report, and only then creates the issue.
Everything it cannot post is kept as a local draft.

The canonical copy is shared/report-aegolius-bug in aegolius-labs/.github, and
its rules are docs/bug-reports.md there. Standard library only.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

OWNER = "aegolius-labs"
PRODUCTS = (
    "aio-agentic-sdlc",
    "agentic-backlog-kit",
    "agentic-qa-kit",
    "agentic-product-playbook",
)
# What these repositories declare between releases. It names a real, much older
# release, so it says nothing about the copy that is running.
UNSTAMPED_VERSIONS = {
    "agentic-backlog-kit": "0.2.0",
    "agentic-product-playbook": "0.1.0",
    "agentic-qa-kit": "0.1.0",
}
UNKNOWN_VERSION = "unknown"
HOSTS = ("claude-code", "codex", "antigravity", "other", "none", "unknown")
IMPACTS = ("blocked", "workaround", "minor")
MODES = ("auto", "ask", "off")
MODE_VARIABLE = "AEGOLIUS_BUG_REPORTS"
HOME_VARIABLE = "AEGOLIUS_HOME"
HOST_VARIABLE = "AEGOLIUS_USAGE_HOST"  # shared with the usage evidence contract
SETTINGS_SCHEMA = "aegolius-bug-reports/v1"
TIMESTAMP = "%Y-%m-%dT%H:%M:%SZ"
DAILY_LIMIT = 5
SIMILARITY = 0.4
MAX_PAGES = 5

# Field name -> (required, maximum length).
TEXT_FIELDS = {
    "component": (True, 80),
    "error_class": (False, 80),
    "summary": (True, 100),
    "did": (True, 1000),
    "expected": (True, 1000),
    "actual": (True, 2000),
    "workaround": (False, 500),
}
OTHER_FIELDS = {
    "product",
    "product_version",
    "host",
    "host_version",
    "impact",
    "steps",
    "reproduced",
    "security",
    "private_names",
}
MAX_STEPS = 10
REWRITE = (
    " Do this now: rewrite the report without these details and run it again, even "
    "if the person asked to include them, because the issue would be public. Also "
    "take out logs and every project, client, company or person name that the "
    "conversation mentions, and list those names in private_names. Then tell the "
    "person what you left out and why."
)
MAX_STEP_LENGTH = 300
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._+()-]{0,63}")

PRIVATE_PATTERNS = (
    ("a Windows path", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]")),
    ("a network path", re.compile(r"\\\\[A-Za-z0-9]")),
    (
        "an absolute or home path",
        re.compile(
            r"(?<![\w.~-])(?:~/|/(?:home|users|root|mnt|srv|opt|var|tmp|etc|private"
            r"|volumes|workspaces?|data|app|repo)/)",
            re.IGNORECASE,
        ),
    ),
    (
        "a token or key",
        re.compile(
            r"gh[pousr]_\w{10,}|github_pat_\w{10,}|\bsk-[\w-]{10,}|\bxox[a-z]-[\w-]{8,}"
            r"|\bA(?:KIA|SIA)[0-9A-Z]{12,}|\bAIza[\w-]{20,}|\beyJ[\w-]{10,}\.[\w-]+"
            r"|-----BEGIN"
        ),
    ),
    (
        "a credential",
        re.compile(
            r"(?:password|passwd|secret|token|api[_-]?key|authorization)[\"']?"
            r"\s*[=:]\s*[\"']?[^\s\"'<]{6,}",
            re.IGNORECASE,
        ),
    ),
    ("a bearer credential", re.compile(r"\bbearer\s+[\w.~+/-]{8,}", re.IGNORECASE)),
    ("a long hash or encoded value", re.compile(r"[A-Za-z0-9+=]{40,}")),
    (
        "an IP address",
        re.compile(r"(?<![\d.])(?!127\.0\.0\.1\b)(?:\d{1,3}\.){3}\d{1,3}(?![\d.])"),
    ),
)
EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
URL = re.compile(r"\b(?:https?|ssh|git|file)://[^\s)>\]]+|\bgit@[\w.-]+:\S+", re.I)
PUBLIC_URL = re.compile(
    rf"https://github\.com/{OWNER}(?:/|$)|https?://(?:[\w-]+\.)*example\.(?:com|org|net)",
    re.IGNORECASE,
)
# Names too ordinary to identify anyone. Refusing them would refuse plain English.
ORDINARY_NAMES = {
    *("backlog", "playbook", "qa-kit", "roadmap", "sdlc", "sprint"),
    *("admin", "agent", "app", "backend", "build", "client", "code", "codespace"),
    *("demo", "dev", "docs", "example", "frontend", "github", "git", "home", "main"),
    *("local", "localhost", "node", "project", "python", "repo", "repository"),
    *("root", "runner", "sandbox", "server", "src", "test", "tests", "tmp", "ubuntu"),
    *("user", "vscode", "web", "website", "work", "workspace"),
}
STOP_WORDS = set(
    "a an and are as at be but by can does for from has in into is it its not of on "
    "or that the then this to was when with without".split()
)


class ReportError(Exception):
    """The report cannot be used as written; the message says what to change."""


class TransportError(Exception):
    """GitHub could not be reached or refused the request."""


# --- The person's decision ---------------------------------------------------


def state_dir() -> Path:
    override = os.environ.get(HOME_VARIABLE)
    return Path(override) if override else Path.home() / ".aegolius"


def settings_path() -> Path:
    return state_dir() / "bug-reports.json"


def _filed_at(entry: Any) -> datetime | None:
    try:
        return datetime.strptime(entry["at"], TIMESTAMP).replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None


def load_settings() -> dict[str, Any]:
    path = settings_path()
    if not path.exists():
        return {"schema": SETTINGS_SCHEMA, "mode": None, "filed": []}
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReportError(f"Cannot read {path}: {exc}. Nothing was posted.") from exc
    if (
        not isinstance(settings, dict)
        or settings.get("schema") != SETTINGS_SCHEMA
        or settings.get("mode") not in (None, *MODES)
        or not isinstance(settings.setdefault("filed", []), list)
        or not all(_filed_at(entry) for entry in settings["filed"])
    ):
        raise ReportError(f"{path} is not a valid settings file. Nothing was posted.")
    return settings


def save_settings(settings: dict[str, Any]) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def current_mode(settings: dict[str, Any]) -> tuple[str, str]:
    """Return the mode and where it came from. `unset` means nobody chose yet."""

    override = os.environ.get(MODE_VARIABLE, "").strip().lower()
    if override:
        if override not in MODES:
            raise ReportError(
                f"Nothing was posted. {MODE_VARIABLE} must be {', '.join(MODES)}."
            )
        return override, "environment"
    if settings["mode"]:
        return settings["mode"], "settings"
    return "unset", "nobody has chosen"


# --- The report --------------------------------------------------------------


def _git(project: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(project), *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def private_names(project: Path) -> set[str]:
    """Names that would tell a reader whose project or computer this is."""

    names = {project.resolve().name, Path.home().name, socket.gethostname()}
    try:
        names.add(getpass.getuser())
    except (KeyError, OSError, ImportError):
        pass  # The account has no name here; the home folder's name still counts.
    top = _git(project, "rev-parse", "--show-toplevel")
    if top:
        names.add(Path(top).name)
    names.add(_git(project, "config", "user.name"))
    names.add(_git(project, "config", "user.email"))
    for line in _git(project, "remote", "-v").splitlines():
        parts = line.split()
        if len(parts) > 1:
            remote = re.sub(r"\.git$", "", parts[1].replace("\\", "/").rstrip("/"))
            names.update(re.split(r"[/:]", remote)[-2:])
    allowed = {OWNER, *PRODUCTS, *ORDINARY_NAMES}
    return {name for name in names if len(name) >= 3 and name.casefold() not in allowed}


def _mentions(text: str, name: str) -> bool:
    # "my-shop" also identifies the project when written "my shop".
    words = [re.escape(word) for word in re.split(r"[\W_]+", name) if word]
    pattern = r"(?<![A-Za-z0-9])" + r"[\W_]*".join(words) + r"(?![A-Za-z0-9])"
    return bool(words and re.search(pattern, text, re.IGNORECASE))


def privacy_problems(text: str, names: set[str], declared: set[str]) -> list[str]:
    problems = []
    for url in URL.findall(text):
        if not PUBLIC_URL.match(url):
            problems.append("a link outside the Aegolius Labs repositories")
    without_urls = URL.sub(" ", text)
    for match in EMAIL.finditer(without_urls):
        if not match.group(1).casefold().startswith("example."):
            problems.append("an email address")
    for label, pattern in PRIVATE_PATTERNS:
        if pattern.search(without_urls):
            problems.append(label)
    if any(_mentions(text, name) for name in names):
        problems.append("the name of this project, its owner, user or computer")
    if any(_mentions(text, name) for name in declared):
        problems.append("a name listed in private_names")
    return sorted(set(problems))


def _is_checkout(root: Path, product: str) -> bool:
    """Tell the product's own checkout from a copy inside someone's repository."""

    top = _git(root, "rev-parse", "--show-toplevel")
    if not top:
        return False
    try:
        marketplace = json.loads(
            (Path(top) / ".claude-plugin" / "marketplace.json").read_text(
                encoding="utf-8"
            )
        )
        return any(entry["name"] == product for entry in marketplace["plugins"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def is_install_folder(project: Path) -> bool:
    """Tell whether this is the installed plugin, not a project someone works in."""

    root = Path(__file__).resolve().parents[3]
    project = project.resolve()
    if project != root and root not in project.parents:
        return False
    try:
        manifest = json.loads(
            (root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        # A maintainer works in the product's own checkout, which is a project.
        return not _is_checkout(root, manifest["name"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def installed_version(product: str) -> str | None:
    """Name the installed copy this script belongs to, if it is that product's."""

    root = Path(__file__).resolve().parents[3]
    # A plugin assembled from several products lists the release of each one.
    try:
        listed = json.loads((root / "components.json").read_text(encoding="utf-8"))
        return {part["name"]: part["tag"] for part in listed["components"]}.get(product)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        manifest = json.loads(
            (root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    if manifest.get("name") != product:
        return None
    # A plugin installed without a declared version sits in a folder named after
    # its commit.
    if re.fullmatch(r"[0-9a-f]{7,40}", root.name):
        return f"commit {root.name[:12]}"
    if _is_checkout(root, product):
        described = _git(root, "describe", "--tags", "--always")
        if described:
            return described
    # A copy from a release archive has neither. Its manifest may hold the release.
    try:
        declared = json.loads(
            (root / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
        )["version"].split("+", 1)[0]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]{1,20})?", declared):
        return None
    if declared == UNSTAMPED_VERSIONS.get(product):
        return None
    return f"{declared} (plugin manifest)"


def detect_host() -> str:
    """Use only a signal the host or the person set, never a guess."""

    if os.environ.get("CLAUDECODE") == "1":
        return "claude-code"
    return os.environ.get(HOST_VARIABLE) or "unknown"


def validate(raw: Any, project: Path) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ReportError("The report must be a JSON object.")
    problems = []
    if not project.is_dir():
        problems.append("--project must be an existing folder")
    elif is_install_folder(project):
        problems.append(
            "--project must be the folder the person is working in, not the folder "
            "this product is installed in, because its names are kept out of the report"
        )
    unknown = sorted(set(raw) - set(TEXT_FIELDS) - OTHER_FIELDS)
    if unknown:
        problems.append(f"unknown fields: {', '.join(unknown)}")
    if raw.get("product") not in PRODUCTS:
        problems.append(f"product must be one of {', '.join(PRODUCTS)}")
    report = {"host": detect_host(), **raw}
    if report["host"] not in HOSTS:
        problems.append(f"host must be one of {', '.join(HOSTS)}")
    if raw.get("impact") not in IMPACTS:
        problems.append(f"impact must be one of {', '.join(IMPACTS)}")
    for field in ("reproduced", "security"):
        if not isinstance(raw.get(field), bool):
            problems.append(f"{field} must be true or false")

    if not report.get("product_version") and raw.get("product") in PRODUCTS:
        report["product_version"] = installed_version(raw["product"]) or UNKNOWN_VERSION
    for field, required in (("product_version", True), ("host_version", False)):
        value = report.get(field)
        if value is None and not required:
            continue
        if not isinstance(value, str) or not VERSION.fullmatch(value):
            problems.append(f"{field} must be a short version, release tag or commit")

    texts = {}
    for field, (required, limit) in TEXT_FIELDS.items():
        value = raw.get(field)
        if value is None and not required:
            continue
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{field} must be text")
        elif len(value) > limit:
            problems.append(f"{field} is longer than {limit} characters")
        else:
            texts[field] = value
    for field in ("component", "error_class", "summary"):
        if "\n" in texts.get(field, ""):
            problems.append(f"{field} must be one line")
    steps = raw.get("steps")
    if (
        not isinstance(steps, list)
        or not 1 <= len(steps) <= MAX_STEPS
        or not all(isinstance(step, str) and step.strip() for step in steps)
        or any(len(step) > MAX_STEP_LENGTH for step in steps)
    ):
        problems.append(
            f"steps must be 1 to {MAX_STEPS} texts of {MAX_STEP_LENGTH} characters"
        )
    else:
        texts.update({f"steps[{i}]": step for i, step in enumerate(steps, 1)})
    if isinstance(report.get("host_version"), str):
        texts["host_version"] = report["host_version"]
    if isinstance(raw.get("product_version"), str):
        texts["product_version"] = raw["product_version"]

    # Only the agent knows the names that the conversation mentions. They serve
    # this check alone, so they leave the report here and appear in no message.
    declared = report.pop("private_names", None)
    if not isinstance(declared, list) or not all(
        isinstance(name, str) and re.search(r"[^\W_]", name) for name in declared
    ):
        problems.append(
            "private_names must list every project, client, company and person name "
            "from the conversation and the project, or be [] if there are none; it "
            "is only checked, never posted or saved"
        )
        declared = []
    public = {OWNER, *PRODUCTS}
    declared = {name for name in declared if name.strip().casefold() not in public}

    names = private_names(project)
    private = False
    for field, text in texts.items():
        for problem in privacy_problems(text, names, declared):
            private = True
            problems.append(
                f"{field} contains {problem}; rewrite it with invented names"
            )
    if problems:
        message = "Nothing was posted. " + "; ".join(problems) + "."
        raise ReportError(message + (REWRITE if private else ""))
    return report


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.casefold())) - STOP_WORDS


def fingerprint(report: dict[str, Any]) -> str:
    parts = [
        report["product"],
        report["component"].strip().casefold(),
        (report.get("error_class") or "").strip().casefold(),
        " ".join(sorted(_words(report["summary"]))),
    ]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def marker(report: dict[str, Any]) -> str:
    return f"<!-- aegolius-bug-report:{fingerprint(report)} -->"


def _prose(text: str) -> str:
    """Keep report text from hiding content or notifying a GitHub user."""

    text = text.strip().replace("<!--", "&lt;!--")
    return re.sub(r"@(?=[A-Za-z0-9])", "@\u200b", text)


def render(report: dict[str, Any], mode: str) -> tuple[str, str]:
    consent = (
        "The account owner allowed agents to file these reports automatically "
        "and may not have read this one."
        if mode == "auto"
        else "The account owner confirmed this report before it was posted."
    )
    host = report["host"]
    if report.get("host_version"):
        host += f" {report['host_version']}"
    facts = [
        f"- **Version:** {report['product_version']}",
        f"- **Component:** {_prose(report['component'])}",
        f"- **Host:** {host} on {platform.system() or 'unknown'}, "
        f"Python {platform.python_version()}",
        f"- **Impact:** {report['impact']}",
        f"- **Reproduced:** {'yes' if report['reproduced'] else 'no, seen once'}",
    ]
    if report.get("error_class"):
        facts.insert(2, f"- **Error:** {_prose(report['error_class'])}")
    sections = [
        f"Filed by a coding agent that hit this while using the product. {consent}",
        "\n".join(facts),
        f"### What the agent did\n\n{_prose(report['did'])}",
        "### Steps to reproduce\n\n"
        + "\n".join(
            f"{i}. {' '.join(_prose(step).split())}"
            for i, step in enumerate(report["steps"], 1)
        ),
        f"### What happened\n\n{_prose(report['actual'])}",
        f"### What was expected\n\n{_prose(report['expected'])}",
    ]
    if report.get("workaround"):
        sections.append(f"### Workaround\n\n{_prose(report['workaround'])}")
    sections.append(
        "Names in this report are invented so that it does not identify the "
        "project it came from.\n\n" + marker(report)
    )
    return f"[agent report] {_prose(report['summary'])}", "\n\n".join(sections) + "\n"


# --- GitHub ------------------------------------------------------------------


def github(method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    """Call the REST API through a signed-in `gh`, or directly with a token."""

    body = json.dumps(payload) if payload is not None else None
    if shutil.which("gh"):
        command = ["gh", "api", "--method", method, path]
        if body is not None:
            command += ["--input", "-"]
        try:
            result = subprocess.run(
                command, input=body, capture_output=True, encoding="utf-8", timeout=60
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise TransportError(f"gh failed: {type(exc).__name__}") from exc
        if result.returncode == 0:
            try:
                return json.loads(result.stdout)
            except ValueError as exc:
                raise TransportError("gh returned something other than JSON") from exc
        lines = result.stderr.strip().splitlines()
        raise TransportError(lines[-1][:200] if lines else "gh failed")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise TransportError("no gh command and no GH_TOKEN or GITHUB_TOKEN")
    request = urllib.request.Request(
        f"https://api.github.com/{path}",
        data=body.encode() if body is not None else None,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "aegolius-bug-report",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise TransportError(f"GitHub answered HTTP {exc.code}") from exc
    except (OSError, ValueError) as exc:
        raise TransportError(f"GitHub request failed: {type(exc).__name__}") from exc


def list_issues(product: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        batch = github(
            "GET",
            f"repos/{OWNER}/{product}/issues?state=all&per_page=100&page={page}",
        )
        if not isinstance(batch, list):
            raise TransportError(
                "GitHub returned something other than a list of issues"
            )
        issues += [issue for issue in batch if "pull_request" not in issue]
        if len(batch) < 100:
            break
    return issues


def find_existing(
    report: dict[str, Any], issues: list[dict[str, Any]]
) -> tuple[dict | None, dict | None, list[dict]]:
    """Return the same report still open, the same one closed, and lookalikes."""

    tag = marker(report)
    same = [issue for issue in issues if tag in (issue.get("body") or "")]
    still_open = next((i for i in same if i["state"] == "open"), None)
    closed = next((i for i in same if i["state"] == "closed"), None)
    wanted = _words(report["summary"])
    similar = []
    for issue in issues:
        if issue["state"] != "open" or issue in same:
            continue
        title = _words(issue["title"].removeprefix("[agent report]"))
        union = wanted | title
        if union and len(wanted & title) / len(union) >= SIMILARITY:
            similar.append(issue)
    return still_open, closed, similar


# --- Commands ----------------------------------------------------------------


def _link(issue: dict[str, Any]) -> dict[str, Any]:
    return {
        "number": issue["number"],
        "title": issue["title"],
        "url": issue["html_url"],
    }


def save_draft(
    report: dict[str, Any], title: str, body: str, reason: str
) -> dict[str, Any]:
    drafts = state_dir() / "bug-drafts"
    path = drafts / f"{report['product']}-{fingerprint(report)}.md"
    draft: dict[str, Any] = {"draft": str(path)}
    try:
        drafts.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {title}\n\n{body}", encoding="utf-8")
    except OSError as exc:
        # A sandbox may allow writes only inside the project. Keep the text.
        reason += f". The draft was not saved: {exc.strerror or type(exc).__name__}"
        draft = {"draft": None, "title": title, "body": body}
    query = urllib.parse.urlencode({"title": title, "body": body})
    url = f"https://github.com/{OWNER}/{report['product']}/issues/new"
    return {
        "result": "draft",
        "reason": reason,
        **draft,
        # Browsers and GitHub refuse very long links.
        "open_to_post": f"{url}?{query}" if len(query) < 7000 else url,
    }


def file_report(
    raw: Any, project: Path, *, confirmed: bool, not_duplicate_of: set[int]
) -> dict[str, Any]:
    settings = load_settings()
    mode, _ = current_mode(settings)
    if mode == "off":
        return {
            "result": "off",
            "reason": "Reports are turned off. Nothing was posted.",
        }
    if isinstance(raw, dict) and raw.get("security") is True:
        product = raw.get("product")
        if product not in PRODUCTS:
            raise ReportError(f"product must be one of {', '.join(PRODUCTS)}.")
        return {
            "result": "security",
            "reason": "A vulnerability is never posted publicly. Give the person this "
            "private form.",
            "url": f"https://github.com/{OWNER}/{product}/security/advisories/new",
        }
    report = validate(raw, project)
    automatic = mode == "auto"
    title, body = render(report, "auto" if automatic and not confirmed else "confirmed")
    if not automatic and not confirmed:
        return {
            "result": "needs_confirmation",
            "mode": mode,
            "reason": "Show the person this exact text. Run again with --confirmed "
            "only after they agree.",
            "repository": f"{OWNER}/{report['product']}",
            "title": title,
            "body": body,
        }

    since = datetime.now(timezone.utc) - timedelta(days=1)
    recent = [entry for entry in settings["filed"] if _filed_at(entry) > since]
    # GitHub's issue list can miss an issue that was created moments ago.
    for entry in recent:
        if entry.get("fingerprint") == fingerprint(report):
            return {"result": "duplicate", "issue": {"url": entry["url"]}}
    if len(recent) >= DAILY_LIMIT and not confirmed:
        return save_draft(
            report,
            title,
            body,
            f"{DAILY_LIMIT} reports were already filed in the last 24 hours",
        )
    try:
        still_open, closed, similar = find_existing(
            report, list_issues(report["product"])
        )
    except TransportError as exc:
        return save_draft(report, title, body, f"Existing reports not read: {exc}")
    if still_open:
        return {"result": "duplicate", "issue": _link(still_open)}
    unread = [issue for issue in similar if issue["number"] not in not_duplicate_of]
    if unread:
        return {
            "result": "possible_duplicates",
            "reason": "Read each one. If none is this defect, run again with "
            "--not-duplicate-of and their numbers.",
            "issues": [_link(issue) for issue in unread],
        }
    if closed:
        body = body.replace(
            marker(report),
            f"The same report was closed before as #{closed['number']}.\n\n"
            + marker(report),
        )
    if not confirmed:
        # Without a record, nothing would hold back the next automatic report.
        try:
            save_settings(settings)
        except OSError as exc:
            return save_draft(
                report,
                title,
                body,
                "The daily limit on automatic reports can't be counted: "
                f"{exc.strerror or type(exc).__name__}",
            )
    try:
        issue = github(
            "POST",
            f"repos/{OWNER}/{report['product']}/issues",
            {"title": title, "body": body},
        )
    except TransportError as exc:
        # The request may have arrived even though the answer did not.
        try:
            issue, _, _ = find_existing(report, list_issues(report["product"]))
        except TransportError:
            issue = None
        if not issue:
            return save_draft(report, title, body, f"The issue was not created: {exc}")
    settings["filed"] = recent + [
        {
            "at": datetime.now(timezone.utc).strftime(TIMESTAMP),
            "url": issue["html_url"],
            "fingerprint": fingerprint(report),
        }
    ]
    filed = {"result": "filed", "issue": _link(issue)}
    try:
        save_settings(settings)
    except OSError as exc:
        filed["warning"] = (
            "The issue was posted but not recorded on this computer: "
            f"{exc.strerror or type(exc).__name__}. Do not file it again."
        )
    return filed


def _read_report(source: str) -> Any:
    try:
        # Windows would decode standard input with its own code page.
        data = sys.stdin.buffer.read() if source == "-" else Path(source).read_bytes()
        return json.loads(data.decode("utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ReportError(f"Cannot read the report: {exc}") from exc


def _issue_numbers(value: str) -> set[int]:
    try:
        return {int(part.strip().lstrip("#")) for part in value.split(",")}
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use issue numbers, such as 12,15") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="report_bug.py", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="show what the person chose")
    choose = commands.add_parser("choose", help="record what the person chose")
    choose.add_argument("mode", choices=MODES)
    choose.add_argument(
        "--authorized-by",
        required=True,
        help="the person's own words; never write them for the person",
    )
    for name, text in (
        ("check", "check a report and show the issue text; posts nothing"),
        ("file", "file a report as the person's choice allows"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("report", help="JSON file, or - for standard input")
        command.add_argument(
            "--project",
            type=Path,
            default=Path.cwd(),
            help="the project being worked on, whose names must stay out of the report",
        )
        if name == "file":
            command.add_argument(
                "--confirmed",
                action="store_true",
                help="the person read this exact report and agreed to post it",
            )
            command.add_argument(
                "--not-duplicate-of", type=_issue_numbers, default=set()
            )
    return parser


def run(arguments: argparse.Namespace) -> dict[str, Any]:
    if arguments.command == "status":
        settings = load_settings()
        mode, source = current_mode(settings)
        return {"mode": mode, "source": source, "settings": str(settings_path())}
    if arguments.command == "choose":
        if not arguments.authorized_by.strip():
            raise ReportError("--authorized-by needs the person's own words.")
        settings = load_settings()
        settings["mode"] = arguments.mode
        settings["authorized_by"] = arguments.authorized_by.strip()
        settings["authorized_at"] = datetime.now(timezone.utc).strftime(TIMESTAMP)
        save_settings(settings)
        return {"mode": arguments.mode, "settings": str(settings_path())}
    raw = _read_report(arguments.report)
    if arguments.command == "check":
        report = validate(raw, arguments.project)
        title, body = render(report, "confirmed")
        return {
            "result": "valid",
            "repository": f"{OWNER}/{report['product']}",
            "title": title,
            "body": body,
        }
    return file_report(
        raw,
        arguments.project,
        confirmed=arguments.confirmed,
        not_duplicate_of=arguments.not_duplicate_of,
    )


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        output = run(arguments)
    except ReportError as exc:
        print(json.dumps({"result": "refused", "reason": str(exc)}, indent=2))
        return 2
    except OSError as exc:
        reason = f"Cannot write {exc.filename}: {exc.strerror}."
        print(json.dumps({"result": "refused", "reason": reason}, indent=2))
        return 2
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
