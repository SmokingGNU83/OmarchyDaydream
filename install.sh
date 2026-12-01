#!/usr/bin/env bash
# omarchy-daydream installer. Idempotent; safe to run again.
#
#   From a git clone (pinned install):  ./install.sh
#       Installs exactly the clone's checked-out commit as the plugin, then
#       continues from the installed copy. Nothing is fetched from the network.
#   From inside the plugin folder (the "Finish setup" path, or after
#   `omarchy plugin add`):  bash ~/.config/omarchy/plugins/smokinggnu83.daydream/install.sh
#   On stdin (development):  bash < install.sh
#       Adds the plugin from OMARCHY_DAYDREAM_REPO, or updates it.
#
# Environment:
#   OMARCHY_DAYDREAM_REPO     git URL to add the plugin from (stdin mode only)
#   OMARCHY_DAYDREAM_DRY_RUN  1 = print privileged/system commands as "DRY: ..."
#                             instead of running them; files in $HOME are
#                             still written (used by tests/test_install.sh)
#   OMARCHY_DAYDREAM_UINPUT   uinput device to check (tests only)
set -euo pipefail

ID="smokinggnu83.daydream"
REPO="${OMARCHY_DAYDREAM_REPO:-https://github.com/SmokingGNU83/OmarchyDaydream.git}"
DRY="${OMARCHY_DAYDREAM_DRY_RUN:-0}"
UINPUT="${OMARCHY_DAYDREAM_UINPUT:-/dev/uinput}"
PLUGINS_DIR="$HOME/.config/omarchy/plugins"
CFG_DIR="$HOME/.config/omarchy-daydream"
INSTALLED="$CFG_DIR/.installed"
UNIT_NAME="omarchy-daydream"
UNIT_DIR="$HOME/.config/systemd/user"
BIN_DIR="$HOME/.local/bin"
RULE_NAME="70-omarchy-daydream-uinput.rules"
RULE_DEST="/etc/udev/rules.d/$RULE_NAME"
PACKAGES=(python-bleak python-evdev)

step() { printf '\n==> [%s/8] %s\n' "$1" "$2"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '    warning: %s\n' "$*" >&2; }
die() {
  printf 'omarchy-daydream install: %s\n' "$*" >&2
  exit 1
}

# Runs a privileged or system-changing command, or prints it in dry-run mode.
run() {
  if [[ $DRY == 1 ]]; then
    printf 'DRY:'
    printf ' %s' "$@"
    printf '\n'
  else
    "$@"
  fi
}

# Appends key=1 to .installed unless it is already there.
record() {
  mkdir -p "$CFG_DIR"
  touch "$INSTALLED"
  grep -qx "$1=1" "$INSTALLED" || printf '%s=1\n' "$1" >>"$INSTALLED"
}

# The directory this script lives in, if it is a plugin checkout; empty when
# piped (BASH_SOURCE is empty then) or run from somewhere else.
plugin_dir_of_self() {
  local self="${BASH_SOURCE[0]:-}" dir
  [[ -n $self && -f $self ]] || return 0
  dir="$(dirname "$(readlink -f "$self")")"
  [[ -f $dir/manifest.json ]] && printf '%s\n' "$dir"
  return 0
}

# Install the commit checked out in a git clone of this repository as the
# plugin, so what runs is exactly what the user cloned and checked: a pinned
# tag stays pinned. Uncommitted edits in the clone are not installed.
install_from_checkout() {
  local src="$1" commit top url dest="$PLUGINS_DIR/$ID"
  # The folder must be the top of its own clone, not a copy inside some other repo.
  top=$(git -C "$src" rev-parse --show-toplevel 2>/dev/null) || top=""
  [[ -n $top && $(readlink -f "$top") == "$src" ]] &&
    commit=$(git -C "$src" rev-parse --verify --quiet 'HEAD^{commit}' 2>/dev/null) ||
    die "$src is not a git clone. Get the plugin with: git clone --branch <version> https://github.com/SmokingGNU83/OmarchyDaydream.git"
  if [[ -n $(git -C "$src" status --porcelain --untracked-files=no 2>/dev/null) ]]; then
    warn "$src has uncommitted changes; they will not be installed"
  fi
  info "Installing commit $commit from $src"
  if plugin_installed; then
    replace_plugin_from "$src" "$commit"
  else
    run omarchy plugin add "$src" --enable --yes
    # Point the installed copy back at the clone's own upstream, so it does not
    # depend on the clone staying where it is.
    url=$(git -C "$src" remote get-url origin 2>/dev/null) || url=""
    if [[ $url == https://* ]]; then
      run git -C "$dest" remote set-url origin "$url"
    fi
  fi
}

# Swap an installed plugin folder for a fresh clone of $src at $commit. A
# fetch into the existing folder cannot work: a `git clone --depth 1` has
# shallow roots, which git refuses to fetch into a full clone. The folder
# keeps the id, so the bar placement and settings stay; the old folder's
# origin is kept so `omarchy plugin update` still pulls from where it did.
replace_plugin_from() {
  local src="$1" commit="$2" dest="$PLUGINS_DIR/$ID" url got
  local stage="$PLUGINS_DIR/.$ID.new.$$" old="$PLUGINS_DIR/.$ID.old.$$"
  [[ -d $dest/.git ]] || die "$dest is not a git checkout; run uninstall.sh first, then this again"
  [[ -z $(git -C "$dest" status --porcelain 2>/dev/null) ]] ||
    die "$dest has local changes; commit or discard them, then run this again"
  url=$(git -C "$dest" remote get-url origin 2>/dev/null) || url=""
  if [[ -z $url ]]; then
    url=$(git -C "$src" remote get-url origin 2>/dev/null) || url=""
    [[ $url == https://* ]] || url=""
  fi
  rm -rf "$stage" "$old"
  git clone --quiet -- "$src" "$stage" 2>/dev/null || { rm -rf "$stage"; die "could not copy $src"; }
  got=$(git -C "$stage" rev-parse HEAD)
  [[ $got == "$commit" ]] || { rm -rf "$stage"; die "copied $got, expected $commit"; }
  if [[ -n $url ]]; then
    git -C "$stage" remote set-url origin "$url"
  else
    git -C "$stage" remote remove origin
  fi
  mv "$dest" "$old"
  mv "$stage" "$dest"
  rm -rf "$old"
  info "$dest is now at $commit"
}

# 0 when omarchy lists the plugin. Falls back to the folder when the shell
# cannot be asked.
plugin_installed() {
  local list
  if list=$(omarchy plugin list --json 2>/dev/null) && jq -e . >/dev/null 2>&1 <<<"$list"; then
    jq -e --arg id "$ID" 'any(.[]; .id == $id)' >/dev/null <<<"$list"
  else
    [[ -f $PLUGINS_DIR/$ID/manifest.json ]]
  fi
}

# 0 when the widget already sits somewhere on the bar.
on_bar() {
  omarchy bar get "$ID" id >/dev/null 2>&1 && return 0
  local shell_json="$HOME/.config/omarchy/shell.json"
  [[ -f $shell_json ]] && jq -e --arg id "$ID" '
    any(.bar.layout[]?[]?; (if type == "object" then .id else . end) == $id)
  ' "$shell_json" >/dev/null 2>&1
}

main() {
  local plugin_dir
  plugin_dir="$(plugin_dir_of_self)"

  step 1 "Checking the system"
  command -v omarchy >/dev/null || die "the 'omarchy' command is not on PATH; this installer is for Omarchy"
  ((EUID != 0)) || die "run this as your normal user, not root (it uses sudo where needed)"
  info "Omarchy found, running as $(id -un)"

  step 2 "Plugin $ID"
  # Compare resolved paths: ~/.config may be a symlink.
  if [[ -n $plugin_dir && $plugin_dir == "$(readlink -f "$PLUGINS_DIR/$ID")" ]]; then
    info "Running from the plugin folder $plugin_dir; skipping add/update"
  else
    if [[ -n $plugin_dir ]]; then
      install_from_checkout "$plugin_dir"
    elif plugin_installed; then
      run omarchy plugin update "$ID" --yes || warn "update failed; continuing with the installed copy"
    else
      run omarchy plugin add "$REPO" --enable --yes
    fi
    plugin_dir="$PLUGINS_DIR/$ID"
    if [[ ! -f $plugin_dir/install.sh ]]; then
      [[ $DRY == 1 ]] || die "no install.sh in $plugin_dir after adding the plugin"
      run exec bash "$plugin_dir/install.sh"
      return 0
    fi
    info "Continuing from $plugin_dir/install.sh"
    # stdin may be a spent pipe; hand the terminal to the real run when there is one.
    if { : </dev/tty; } 2>/dev/null; then
      exec bash "$plugin_dir/install.sh" </dev/tty
    fi
    exec bash "$plugin_dir/install.sh"
  fi

  step 3 "Python packages"
  local missing=() pkg
  for pkg in "${PACKAGES[@]}"; do
    pacman -Q -- "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
  done
  if ((${#missing[@]})); then
    run omarchy pkg add "${missing[@]}"
  else
    info "${PACKAGES[*]} already installed"
  fi

  step 4 "uinput access"
  if python3 -c 'import os,sys; sys.exit(0 if os.access(sys.argv[1], os.W_OK) else 1)' "$UINPUT"; then
    info "$UINPUT is writable"
  else
    info "$UINPUT is not writable; installing a udev rule (sudo)"
    run sudo install -m 0644 "$plugin_dir/udev/$RULE_NAME" "$RULE_DEST"
    run sudo udevadm control --reload-rules
    run sudo udevadm trigger --name-match=uinput
    record udev_rule
    info "If the controller still cannot move the pointer, log out and back in."
  fi

  step 5 "Bluetooth service"
  if systemctl is-active --quiet bluetooth && systemctl is-enabled --quiet bluetooth; then
    info "bluetooth.service is enabled and running"
  else
    run sudo systemctl enable --now bluetooth
    record bluetooth_enabled
  fi

  step 6 "Command and user service"
  local link="$BIN_DIR/$UNIT_NAME" target="$plugin_dir/bin/omarchy-daydream"
  mkdir -p "$BIN_DIR"
  # A plugin folder copied from a filesystem without exec bits (e.g. CIFS)
  # loses them; `which` then ignores the launcher and the bar widget stays on
  # "Finish setup". Restore them on our own scripts.
  local f
  for f in "$target" "$plugin_dir/install.sh" "$plugin_dir/uninstall.sh"; do
    if [[ -e $f ]]; then
      chmod u+x "$f" || warn "could not make $f executable"
    fi
  done
  if [[ -e $link && ! -L $link ]] && ! cmp -s "$link" "$target"; then
    warn "$link is a regular file that is not ours; not overwriting it. Remove it and run this again."
  else
    ln -sfn "$target" "$link"
    info "$link -> $target"
  fi
  case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) warn "$BIN_DIR is not on your PATH" ;;
  esac
  mkdir -p "$UNIT_DIR"
  install -m 0644 "$plugin_dir/systemd/$UNIT_NAME.service" "$UNIT_DIR/$UNIT_NAME.service"
  info "installed $UNIT_DIR/$UNIT_NAME.service"
  local was_active=0
  systemctl --user is-active --quiet "$UNIT_NAME" && was_active=1
  run systemctl --user daemon-reload
  run systemctl --user enable --now "$UNIT_NAME"
  if ((was_active)); then
    run systemctl --user restart "$UNIT_NAME"
  fi

  step 7 "Bar widget"
  if on_bar; then
    info "$ID is already on the bar"
  else
    run omarchy bar put "$ID" --section right
  fi

  step 8 "Done"
  info "Hold Home on the controller, then click Pair in the bar menu."
  info "Check the setup any time with: omarchy-daydream doctor"
}

main "$@"
exit
