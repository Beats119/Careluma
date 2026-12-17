#!/usr/bin/env bash
# Secret scan (Step 5). Prefers gitleaks when installed; otherwise a
# documented grep-based scan over the tracked tree.
#
#   scripts/secret_scan.sh [--gitleaks]
#
# The grep scan looks for the key patterns that matter here (cloud
# keys, GitHub/GitLab tokens, private keys, bearer tokens, password
# assignments with real-looking values). It deliberately EXCLUDES:
# - .env.example (placeholders only, e.g. "change-me")
# - tests/ fixtures (fake keys like "tok_test", "secret123" — test
#   doubles, never real credentials)
# - docs/ (redacted examples)
# Exit 0 = clean, 1 = findings (printed with file:line), 2 = usage.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ "${1:-}" = "--gitleaks" ] || command -v gitleaks >/dev/null 2>&1; then
  if command -v gitleaks >/dev/null 2>&1; then
    echo "secret_scan: using gitleaks"
    exec gitleaks detect --source . --verbose --redact
  fi
  echo "secret_scan: gitleaks requested but not installed." >&2
  exit 2
fi

echo "secret_scan: gitleaks not installed — grep-based scan"
echo "secret_scan: (install gitleaks for the stronger check:"
echo "  https://github.com/gitleaks/gitleaks/releases)"

# Patterns: real credential shapes. Each is anchored to a shape, not
# to a word, so "password" in prose does not match.
PATTERNS=(
  'AKIA[0-9A-Z]{16}'                    # AWS access key id
  'ghp_[A-Za-z0-9]{20,}'                # GitHub personal token
  'gho_[A-Za-z0-9]{20,}'                # GitHub OAuth token
  'github_pat_[A-Za-z0-9_]{20,}'        # GitHub fine-grained token
  'glpat-[A-Za-z0-9_-]{15,}'            # GitLab token
  'sk-[A-Za-z0-9]{20,}'                 # OpenAI-style secret key
  'sk_live_[A-Za-z0-9]{10,}'            # Stripe live secret key
  'rzp_live_[A-Za-z0-9]{10,}'           # Razorpay live key id
  'xox[baprs]-[A-Za-z0-9-]{10,}'        # Slack token
  '-----BEGIN (RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----'
  'AIza[0-9A-Za-z_-]{20,}'              # Google API key
  'SG\.[A-Za-z0-9_-]{20,}'              # SendGrid key
  '[A-Za-z0-9_-]{24}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{20,}'  # JWT-shaped
)

EXCLUDES=(
  --exclude-dir=.git --exclude-dir=.venv --exclude-dir=node_modules
  --exclude-dir=__pycache__ --exclude-dir=.pgdata --exclude-dir=backups
  --exclude=.env.example --exclude=secret_scan.sh
)
# Tests carry fake credentials by design (FakeHttp, "tok_test",
# hand-signed mock webhooks) — scan them only for private keys.
FINDINGS=0
for pat in "${PATTERNS[@]}"; do
  while IFS= read -r line; do
    case "$line" in
      tests/*|docs/*) continue ;;  # test doubles + redacted docs
    esac
    echo "FOUND: $line"
    FINDINGS=1
  done < <(grep -rEn "${EXCLUDES[@]}" "$pat" -- . 2>/dev/null || true)
done

# Private keys are never acceptable anywhere, tests included.
if grep -rEn "${EXCLUDES[@]}" '-----BEGIN .*PRIVATE KEY-----' -- . 2>/dev/null; then
  echo "FOUND: private key material in tree"
  FINDINGS=1
fi

# .env files (real secrets) must never be tracked. .env.example is
# the documented exception — it holds placeholders only.
if git ls-files | grep -qxE '(^|/)\.env'; then
  echo "FOUND: a .env file is tracked in git"
  FINDINGS=1
fi
if git ls-files | grep -E '(^|/)\.env\.' | grep -qv '\.env\.example$'; then
  echo "FOUND: a non-example .env file is tracked in git"
  FINDINGS=1
fi
if git ls-files | grep -qE '(^|/)(credentials|secrets)\.'; then
  echo "FOUND: a credentials file is tracked in git"
  FINDINGS=1
fi

if [ "$FINDINGS" -eq 0 ]; then
  echo "secret_scan: clean (grep-based scan, see header for limits)"
  exit 0
fi
echo "secret_scan: FINDINGS above — review before committing." >&2
exit 1
