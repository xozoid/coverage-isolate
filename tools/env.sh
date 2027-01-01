#!/bin/sh
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_root=$(git -C "$script_dir" rev-parse --show-toplevel)
cd "$repo_root"

upgrade=0
case "${1-}" in
"") ;;
--upgrade) upgrade=1 ;;
*)
  printf 'Usage: %s [--upgrade]\n' "$0" >&2
  exit 2
  ;;
esac
if [ "$#" -gt 1 ]; then
  printf 'Usage: %s [--upgrade]\n' "$0" >&2
  exit 2
fi

if ! command -v uv >/dev/null 2>&1; then
  printf 'uv is required. Install it from https://docs.astral.sh/uv/getting-started/installation/\n' >&2
  exit 1
fi

vale_version=$(sed -n 's/^# version: *//p' .vale.ini)
if [ -z "$vale_version" ]; then
  printf '.vale.ini must contain a "# version: X.Y.Z" line naming the Vale release.\n' >&2
  exit 1
fi
vale_bin=.venv/bin/vale

install_vale() {
  if [ -x "$vale_bin" ] && [ "$("$vale_bin" --version)" = "vale version $vale_version" ]; then
    return
  fi

  case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) vale_platform=Linux_64-bit ;;
  Linux-aarch64 | Linux-arm64) vale_platform=Linux_arm64 ;;
  Darwin-x86_64) vale_platform=macOS_64-bit ;;
  Darwin-arm64) vale_platform=macOS_arm64 ;;
  *)
    printf 'No Vale %s release for %s %s. Install it from https://vale.sh/docs/ into %s.\n' \
      "$vale_version" "$(uname -s)" "$(uname -m)" "$vale_bin" >&2
    return 1
    ;;
  esac

  vale_url="https://github.com/vale-cli/vale/releases/download/v$vale_version/vale_${vale_version}_$vale_platform.tar.gz"
  curl -fsSL "$vale_url" | tar -xz -C "$(dirname -- "$vale_bin")" vale
  "$vale_bin" --version
}

printf 'Syncing Python environment...\n'
if [ "$upgrade" -eq 1 ]; then
  uv lock --upgrade
fi
uv sync --locked --all-groups
uv run prek install

printf 'Installing Vale %s if needed...\n' "$vale_version"
install_vale
"$vale_bin" sync

printf 'Installing npm dependencies...\n'
if ! command -v npm >/dev/null 2>&1; then
  printf 'npm is required. Install Node.js 24 or later, then retry.\n' >&2
  exit 1
fi
npm ci

for env_file in .env .env.leave; do
  if [ ! -e "$env_file" ]; then
    case "$env_file" in
    .env)
      quoted_repo_root=$(printf '%s' "$repo_root" | sed 's/["\\$`]/\\&/g')
      printf '. "%s/.venv/bin/activate"\n' "$quoted_repo_root" >"$env_file"
      ;;
    .env.leave) printf '%s\n' 'deactivate' >"$env_file" ;;
    esac
    printf 'Created %s\n' "$env_file"
  else
    printf 'Preserved existing %s\n' "$env_file"
  fi
done

printf '\nEnvironment setup is complete.\n'
