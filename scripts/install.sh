#!/usr/bin/env bash
#
# agent_builder installer / updater / uninstaller.
#
#   install:    curl -fsSL <raw-url>/scripts/install.sh | bash
#   update:     curl -fsSL <raw-url>/scripts/install.sh | bash -s update
#   uninstall:  curl -fsSL <raw-url>/scripts/install.sh | bash -s uninstall
#
# From an existing clone the same script works directly:
#   ~/tools/agent_builder/scripts/install.sh [install|update|uninstall]
#
# Environment overrides:
#   AGENT_BUILDER_HOME  clone location          (default: ~/tools/agent_builder)
#   AGENT_BUILDER_BIN   shim directory          (default: ~/.local/bin)
#   AGENT_BUILDER_REPO  git URL to clone from
#   AGENT_BUILDER_REF   branch/tag to track     (default: master)

set -euo pipefail

AGENT_BUILDER_HOME="${AGENT_BUILDER_HOME:-$HOME/tools/agent_builder}"
AGENT_BUILDER_BIN="${AGENT_BUILDER_BIN:-$HOME/.local/bin}"
AGENT_BUILDER_REPO="${AGENT_BUILDER_REPO:-https://github.com/rendondeveloper/agent_builder.git}"
AGENT_BUILDER_REF="${AGENT_BUILDER_REF:-master}"

PYTHON_BIN="${PYTHON_BIN:-python3}"
SHIM="$AGENT_BUILDER_BIN/agent_builder"
PATH_MARKER="# added by agent_builder installer"

info() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

require() { command -v "$1" >/dev/null 2>&1 || die "$1 is required but not installed."; }

check_python() {
  require "$PYTHON_BIN"
  "$PYTHON_BIN" - <<'PY' || die "Python 3.11+ is required."
import sys
sys.exit(0 if sys.version_info >= (3, 11) else 1)
PY
}

sync_clone() {
  if [ -d "$AGENT_BUILDER_HOME/.git" ]; then
    info "Updating clone at $AGENT_BUILDER_HOME"
    git -C "$AGENT_BUILDER_HOME" fetch --quiet origin "$AGENT_BUILDER_REF"
    # The clone is a distribution copy, not a place to edit: take the ref as published.
    git -C "$AGENT_BUILDER_HOME" reset --quiet --hard "origin/$AGENT_BUILDER_REF"
    git -C "$AGENT_BUILDER_HOME" clean -qfd
  elif [ -e "$AGENT_BUILDER_HOME" ]; then
    die "$AGENT_BUILDER_HOME exists but is not a git clone. Move it aside and rerun."
  else
    info "Cloning agent_builder into $AGENT_BUILDER_HOME"
    git clone --quiet --branch "$AGENT_BUILDER_REF" "$AGENT_BUILDER_REPO" "$AGENT_BUILDER_HOME"
  fi
}

build_venv() {
  if [ ! -x "$AGENT_BUILDER_HOME/.venv/bin/python" ]; then
    info "Creating virtualenv"
    "$PYTHON_BIN" -m venv "$AGENT_BUILDER_HOME/.venv"
  fi
  info "Installing the CLI"
  "$AGENT_BUILDER_HOME/.venv/bin/pip" install --quiet --upgrade pip
  "$AGENT_BUILDER_HOME/.venv/bin/pip" install --quiet -e "$AGENT_BUILDER_HOME/cli"
}

link_shim() {
  mkdir -p "$AGENT_BUILDER_BIN"
  ln -sf "$AGENT_BUILDER_HOME/.venv/bin/agent_builder" "$SHIM"
  case ":$PATH:" in
    *":$AGENT_BUILDER_BIN:"*) ;;
    *)
      local rc="$HOME/.zshrc"
      [ -n "${BASH_VERSION:-}" ] && [ -f "$HOME/.bashrc" ] && rc="$HOME/.bashrc"
      printf '\nexport PATH="%s:$PATH"  %s\n' "$AGENT_BUILDER_BIN" "$PATH_MARKER" >> "$rc"
      warn "$AGENT_BUILDER_BIN was not on PATH; added it to $rc. Run: source $rc"
      ;;
  esac
}

do_install() {
  require git
  check_python
  sync_clone
  build_venv
  link_shim
  info "Installed $("$SHIM" --version 2>/dev/null || echo agent_builder)"
  info "Next: agent_builder agent set planner claude && cd <your-project> && agent_builder init --yes"
}

do_uninstall() {
  info "Removing $AGENT_BUILDER_HOME"
  rm -rf "$AGENT_BUILDER_HOME"
  rm -f "$SHIM"
  info "Removing user configuration and installed packs"
  rm -rf "$HOME/.config/agent_builder" "$HOME/.local/share/agent_builder"
  for rc in "$HOME/.zshrc" "$HOME/.bashrc"; do
    [ -f "$rc" ] || continue
    if grep -q "$PATH_MARKER" "$rc" 2>/dev/null; then
      # grep -v exits 1 when nothing is left, which is a valid result here.
      { grep -v "$PATH_MARKER" "$rc" || true; } > "$rc.agent_builder-tmp"
      mv "$rc.agent_builder-tmp" "$rc"
      info "Cleaned the PATH entry from $rc"
    fi
    if grep -q "tools/agent_builder/.venv/bin" "$rc" 2>/dev/null; then
      warn "$rc still has a manual agent_builder PATH line; remove it by hand."
    fi
  done
  info "Done. Your projects' .ai/ directories were left untouched."
}

case "${1:-install}" in
  install|update) do_install ;;
  uninstall)      do_uninstall ;;
  *)              die "Unknown command '${1}'. Use: install | update | uninstall" ;;
esac
