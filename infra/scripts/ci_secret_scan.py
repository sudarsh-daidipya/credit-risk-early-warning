"""Cross-platform Git-tracked secret hygiene scanner for CR-EWIS CI (Kaashverse AT-10 pattern)."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Razorpay Live Key", re.compile(r"rzp_live_[A-Za-z0-9]{10,}")),
    ("Razorpay Test Key", re.compile(r"rzp_test_[A-Za-z0-9]{10,}")),
    ("AWS Access Key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("GitHub Token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("Telegram Bot Token", re.compile(r"\b[0-9]{8,10}:AA[A-Za-z0-9_-]{30,}\b")),
    ("Private Key PEM", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("Database Credential URL", re.compile(r"(?:postgres(?:ql)?|mysql)://[^\s\"']+:[^\s\"'@]+@[^\s\"']+")),
)

BINARY_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".pdf", ".xlsx", ".pbix", ".joblib", ".db", ".sqlite", ".zip", ".7z"}
SKIP_FILES = {"infra/scripts/ci_secret_scan.py"}
ALLOWED_TEST_DB_MARKERS = ("u:p@h/db",)


def scan_repo(repo_root: Path) -> list[str]:
    out = subprocess.check_output(["git", "ls-files", "-z"], cwd=str(repo_root))
    rel_paths = [p for p in out.decode("utf-8").split("\0") if p]
    hits: list[str] = []
    for rel in rel_paths:
        norm = rel.replace("\\", "/")
        name = Path(norm).name
        if name in (".neon", "secrets.toml", "saas_control_plane.json") or name.endswith((".pem", ".key", ".7z")):
            hits.append(f"Forbidden tracked file: {norm}")
            continue
        if (name == ".env" or name.startswith(".env.")) and name != ".env.example":
            hits.append(f"Forbidden tracked env file: {norm}")
            continue
        if norm in SKIP_FILES:
            continue
        full = repo_root / rel
        if not full.is_file() or full.suffix.lower() in BINARY_EXTENSIONS:
            continue
        try:
            text = full.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        is_test_file = norm == "services/api/tests/test_api.py"
        for label, rx in SECRET_PATTERNS:
            for match in rx.finditer(text):
                if (
                    label == "Database Credential URL"
                    and is_test_file
                    and any(m in match.group(0) for m in ALLOWED_TEST_DB_MARKERS)
                ):
                    continue
                hits.append(f"{label} detected in {norm}")
                break
    return hits


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    hits = scan_repo(repo_root)
    if hits:
        print("SECRET SCAN FAILED:")
        for item in hits:
            print(f"  - {item}")
        return 1
    print("SECRET SCAN PASSED - 0 leaks detected across Git-tracked files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
