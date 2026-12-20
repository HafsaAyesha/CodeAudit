"""SEC-3: no committed file holds a real GitHub token or a private key.

The test key in tests/functional/repository_integration/test_github.py is generated at run time,
and the GitHub fakes use short made-up tokens ("user-token", "inst-token"), so neither matches.
A private key counts only with a full body (a real 2048-bit key has about 1,600 base64
characters), so truncated examples such as "MIIE..." in the deployment guide don't. The Module 8
secret detector needs real-looking tokens in its fixtures: those deliberate fakes are listed by
file.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SKIP_DIRS = {".git", "node_modules", ".venv", "dist", "__pycache__"}
TOKEN = re.compile(r"\b(?:ghs_|ghp_|gho_|ghu_|ghr_|github_pat_)[A-Za-z0-9_]{20,}")
PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----(.*?)-----END (?:[A-Z]+ )?PRIVATE KEY-----", re.S
)
KEY_BODY_MIN = 200  # base64 characters; real keys have far more, truncated examples fewer

# Deliberate fake tokens: test inputs for the Module 8 secret rule (CA-SEC-004). Each is
# written in two pieces so that this file doesn't hold the token it allows.
FAKE_M8 = "ghp" + "_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789"
FAKE_HELDOUT = "ghp" + "_4fT9kLm2Qx7Rz1Vb8Nc3Yd6Wp0Hs5Je2Ga1K"
KNOWN_FAKES = {
    ("backend/tests/business_rules/static_analysis/test_redaction.py", FAKE_M8),
    ("backend/tests/unit/static_analysis/test_static_engine.py", FAKE_M8),
    (
        "backend/pipeline/data/static_eval/heldout_v2.json",
        FAKE_HELDOUT,
    ),
}


def real_private_keys(text: str) -> list[str]:
    """Private key blocks with a full body (literal "\\n" escapes count as line breaks)."""
    found = []
    for m in PRIVATE_KEY.finditer(text):
        body = re.sub(r"[^A-Za-z0-9+/=]", "", m.group(1).replace("\\n", "\n"))
        if len(body) >= KEY_BODY_MIN:
            found.append(m.group()[:40])
    return found


def suspicious(name: str, text: str) -> list[str]:
    tokens = [m.group() for m in TOKEN.finditer(text) if (name, m.group()) not in KNOWN_FAKES]
    return [f"{name}: {t[:12]}…" for t in tokens] + [
        f"{name}: private key" for _ in real_private_keys(text)
    ]


def _tracked_files() -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, timeout=60
        ).stdout
        return [ROOT / name for name in out.decode().split("\0") if name]
    except (OSError, subprocess.SubprocessError):
        return [
            p
            for p in ROOT.rglob("*")
            if p.is_file() and not SKIP_DIRS & set(p.relative_to(ROOT).parts)
        ]


def test_tracked_files_hold_no_github_token_or_private_key():
    files = _tracked_files()
    assert files, "no files found"
    found = []
    for path in files:
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:4096]:
            continue  # binary (images, archives, Word documents)
        found += suspicious(
            path.relative_to(ROOT).as_posix(), data.decode("utf-8", errors="replace")
        )
    assert found == []


def test_the_patterns_find_real_looking_credentials():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    pem = (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
        .decode()
    )
    assert suspicious("x.py", pem) == ["x.py: private key"]
    assert suspicious("x.env", 'KEY="' + pem.replace("\n", "\\n") + '"') == ["x.env: private key"]
    truncated = "-----BEGIN RSA PRIVATE KEY-----\\nMIIE...\\n-----END RSA PRIVATE KEY-----"
    assert suspicious("docs/x.md", truncated) == []
    assert suspicious("x.py", "t = 'ghs_" + "a1B2" * 9 + "'") == ["x.py: ghs_a1B2a1B2…"]
    assert suspicious("x.py", "github_pat_" + "x" * 30)
    assert suspicious("x.py", "inst-token ghs_short") == []
    # A known fake is allowed only in the file it belongs to.
    fake = FAKE_M8
    assert suspicious("backend/tests/business_rules/static_analysis/test_redaction.py", fake) == []
    assert suspicious("backend/app/main.py", fake) != []
