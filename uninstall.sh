#!/usr/bin/env bash
# omarchy-daydream uninstaller: undoes install.sh steps 6, 7 and 2, and the
# udev rule if install.sh added it. Packages and bluetooth stay as they are
# (it prints how to remove them). --purge also deletes ~/.config/omarchy-daydream.
#
#   bash ~/.config/omarchy/plugins/smokinggnu83.daydream/uninstall.sh [--purge]
#
# OMARCHY_DAYDREAM_DRY_RUN=1 prints system commands instead of running them.
set -euo pipefail

ID="smokinggnu83.daydream"
DRY="${OMARCHY_DAYDREAM_DRY_RUN:-0}"
PLUGINS_DIR="$HOME/.config/omarchy/plugins"
CFG_DIR="$HOME/.config/omarchy-daydream"
INSTALLED="$CFG_DIR/.installed"
UNIT_NAME="omarchy-daydream"
UNIT="$HOME/.config/systemd/user/$UNIT_NAME.service"
LINK="$HOME/.local/bin/omarchy-daydream"
RULE_DEST="/etc/udev/rules.d/70-omarchy-daydream-uinput.rules"

info() { printf '    %s\n' "$*"; }
warn() { printf '    warning: %s\n' "$*" >&2; }

run() {
  if [[ $DRY == 1 ]]; then
    printf 'DRY:'
    printf ' %s' "$@"
    printf '\n'
  else
    "$@"
  fi
}

recorded() { [[ -f $INSTALLED ]] && grep -qx "$1=1" "$INSTALLED"; }

# The paired controller address from config.json, or nothing.
paired_address() {
  local addr
  addr=$(jq -r '.address // empty' "$CFG_DIR/config.json" 2>/dev/null) || return 0
  [[ $addr =~ ^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$ ]] && printf '%s\n' "$addr"
  return 0
}

plugin_known() {
  local list
  if list=$(omarchy plugin list --json 2>/dev/null) && jq -e . >/dev/null 2>&1 <<<"$list"; then
    jq -e --arg id "$ID" 'any(.[]; .id == $id)' >/dev/null <<<"$list"
  else
    [[ -e $PLUGINS_DIR/$ID ]]
  fi
}

main() {
  local purge=0
  case "${1:-}" in
    "") ;;
    --purge) purge=1 ;;
    -h | --help)
      echo "Usage: uninstall.sh [--purge]"
      return 0
      ;;
    *)
      echo "uninstall.sh: unknown option: $1" >&2
      return 1
      ;;
  esac
  ((EUID != 0)) || {
    echo "uninstall.sh: run this as your normal user, not root" >&2
    return 1
  }

  local address
  address="$(paired_address)"  # before --purge deletes the config

  echo "==> User service and command"
  run systemctl --user disable --now "$UNIT_NAME" || warn "could not stop $UNIT_NAME (not installed?)"
  if [[ -e $UNIT || -L $UNIT ]]; then
    rm -f "$UNIT"
    info "removed $UNIT"
  fi
  run systemctl --user daemon-reload || true
  if [[ -L $LINK ]]; then
    if [[ $(readlink "$LINK") == */bin/omarchy-daydream ]]; then
      rm -f "$LINK"
      info "removed $LINK"
    else
      warn "$LINK points to $(readlink "$LINK"); leaving it"
    fi
  elif [[ -e $LINK ]]; then
    warn "$LINK is a regular file, not our link; leaving it"
  fi

  echo "==> udev rule"
  if recorded udev_rule; then
    run sudo rm -f "$RULE_DEST"
    run sudo udevadm control --reload-rules || true
    info "removed $RULE_DEST"
  else
    info "install.sh did not add one; nothing to remove"
  fi

  echo "==> Bar widget and plugin"
  if plugin_known; then
    # Disabling drops the widget's bar entry; remove only does that for an
    # enabled plugin.
    run omarchy plugin disable "$ID" || warn "could not disable $ID"
    run omarchy plugin remove "$ID" --yes || warn "could not remove $ID"
  else
    info "$ID is not installed"
  fi

  echo "==> Left in place"
  info "Packages: sudo pacman -Rs python-bleak python-evdev   (if nothing else needs them)"
  if [[ -n $address ]]; then
    info "BlueZ still knows the controller. To forget it there too: bluetoothctl remove $address"
  fi
  if recorded bluetooth_enabled; then
    info "install.sh enabled bluetooth.service. To turn it off: sudo systemctl disable --now bluetooth"
  fi
  if ((purge)); then
    rm -rf "$CFG_DIR"
    info "removed $CFG_DIR"
  elif [[ -d $CFG_DIR ]]; then
    info "Config: $CFG_DIR (run with --purge to delete it)"
  fi
  echo "Done."
}

main "$@"
exit
