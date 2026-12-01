#!/usr/bin/env bash
# Sandbox test for install.sh / uninstall.sh. Runs everything with a throwaway
# HOME, OMARCHY_DAYDREAM_DRY_RUN=1 and stub omarchy/systemctl/sudo/pacman/
# udevadm/xdg-terminal-exec first on PATH, so nothing real is ever touched.
# Usage: bash tests/test_install.sh
set -euo pipefail

REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT

export HOME="$SANDBOX/home"
unset XDG_CONFIG_HOME
STUBS="$SANDBOX/stubs"
export STUB_LOG="$SANDBOX/stub.log"
export STUB_STATE="$SANDBOX/state"
export OMARCHY_DAYDREAM_DRY_RUN=1
export OMARCHY_DAYDREAM_REPO="http://example.invalid/omarchy-daydream.git"
PLUGDIR="$HOME/.config/omarchy/plugins/smokinggnu83.daydream"
CFG="$HOME/.config/omarchy-daydream"
LINK="$HOME/.local/bin/omarchy-daydream"
UNIT="$HOME/.config/systemd/user/omarchy-daydream.service"
mkdir -p "$HOME" "$STUBS" "$PLUGDIR"
: >"$STUB_LOG"

# The checkout a real `omarchy plugin add` would have cloned (DRY never clones).
tar -C "$REPO" --exclude=.git --exclude=.superpowers --exclude=__pycache__ \
  --exclude=.pytest_cache -cf - . | tar -C "$PLUGDIR" -xf -
chmod +x "$PLUGDIR/install.sh" "$PLUGDIR/uninstall.sh"

# ---------------------------------------------------------------- stubs
# State 1: nothing installed yet. State 2: everything already in place.
write_stub() {
  local name="$1" body="$2"
  cat >"$STUBS/$name" <<EOF
#!/usr/bin/env bash
echo "$name \$*" >>"\$STUB_LOG"
state=\$(cat "\$STUB_STATE")
$body
EOF
  chmod +x "$STUBS/$name"
}

# shellcheck disable=SC2016 # stub bodies expand when the stub runs
write_stub omarchy '
case "$*" in
  "plugin list --json")
    if [[ $state == 1 ]]; then echo "[]"
    else echo "[{\"id\":\"smokinggnu83.daydream\",\"enabled\":true}]"; fi ;;
  "bar get smokinggnu83.daydream id")
    [[ $state == 1 ]] && exit 1
    echo smokinggnu83.daydream ;;
esac
exit 0'
# shellcheck disable=SC2016 # stub bodies expand when the stub runs
write_stub systemctl '
case "$*" in
  "is-active --quiet bluetooth"|"is-enabled --quiet bluetooth"|"--user is-active --quiet omarchy-daydream")
    [[ $state == 1 ]] && exit 3 ;;
esac
exit 0'
# shellcheck disable=SC2016 # stub bodies expand when the stub runs
write_stub pacman '
[[ $* == "-Q -- python-evdev" && $state == 1 ]] && exit 1
exit 0'
write_stub sudo 'exit 1'
write_stub udevadm 'exit 1'
write_stub xdg-terminal-exec 'exit 1'
write_stub bluetoothctl 'exit 1'
export PATH="$STUBS:$PATH"

# ---------------------------------------------------------------- helpers
FAILS=0
pass() { printf '  ok   %s\n' "$1"; }
fail() { printf '  FAIL %s\n' "$1"; FAILS=$((FAILS + 1)); }
has() { if grep -qF -- "$2" <<<"$OUT"; then pass "$1"; else fail "$1 (missing: $2)"; fi; }
hasnt() { if grep -qF -- "$2" <<<"$OUT"; then fail "$1 (unexpected: $2)"; else pass "$1"; fi; }
check() {
  local desc="$1"
  shift
  if "$@"; then pass "$desc"; else fail "$desc"; fi
}
no_sudo_invoked() {
  if grep -q '^\(sudo\|udevadm\|xdg-terminal-exec\|bluetoothctl\) ' "$STUB_LOG"; then
    fail "sudo/udevadm/xdg-terminal-exec/bluetoothctl never invoked"
  else
    pass "sudo/udevadm/xdg-terminal-exec/bluetoothctl never invoked"
  fi
}
# run <state> <uinput-path> <command...>: runs from a neutral cwd.
run() {
  local state="$1" uinput="$2"
  shift 2
  echo "$state" >"$STUB_STATE"
  OUT=$(cd "$SANDBOX" && OMARCHY_DAYDREAM_UINPUT="$uinput" "$@" 2>&1) || {
    printf '%s\n' "$OUT"
    fail "command exited non-zero: $*"
    return 0
  }
}

WRITABLE="$SANDBOX/uinput"
: >"$WRITABLE"
MISSING="$SANDBOX/no-uinput"

# ---------------------------------------------------------------- run 1
echo "run 1: piped, fresh machine"
run 1 "$MISSING" bash -c "bash < '$REPO/install.sh'"
has "adds the plugin" "DRY: omarchy plugin add $OMARCHY_DAYDREAM_REPO --enable --yes"
hasnt "no update on fresh install" "plugin update"
has "re-execs from the clone" "Continuing from $PLUGDIR/install.sh"
has "installs only the missing package" "DRY: omarchy pkg add python-evdev"
hasnt "does not reinstall bleak" "python-bleak"
has "installs the udev rule" "DRY: sudo install -m 0644 $PLUGDIR/udev/70-omarchy-daydream-uinput.rules /etc/udev/rules.d/70-omarchy-daydream-uinput.rules"
has "reloads udev" "DRY: sudo udevadm control --reload-rules"
has "triggers uinput" "DRY: sudo udevadm trigger --name-match=uinput"
has "enables bluetooth" "DRY: sudo systemctl enable --now bluetooth"
has "daemon-reload" "DRY: systemctl --user daemon-reload"
has "enables the service" "DRY: systemctl --user enable --now omarchy-daydream"
hasnt "no restart when not running" "systemctl --user restart"
has "places the widget" "DRY: omarchy bar put smokinggnu83.daydream --section right"
has "prints next steps" "Hold Home on the controller, then click Pair in the bar menu."
check "link points into the plugin" [ "$(readlink "$LINK")" = "$PLUGDIR/bin/omarchy-daydream" ]
check "launcher is executable (copies from no-exec filesystems)" [ -x "$PLUGDIR/bin/omarchy-daydream" ]
check "unit installed" cmp -s "$UNIT" "$REPO/systemd/omarchy-daydream.service"
check "unit starts with the graphical session" grep -qx "WantedBy=graphical-session.target" "$UNIT"
check "unit stops with the graphical session" grep -qx "PartOf=graphical-session.target" "$UNIT"
check "unit gives up after repeated failures" grep -qx "StartLimitBurst=5" "$UNIT"
check ".installed records udev_rule" grep -qx udev_rule=1 "$CFG/.installed"
check ".installed records bluetooth_enabled" grep -qx bluetooth_enabled=1 "$CFG/.installed"
no_sudo_invoked
INSTALLED_1=$(cat "$CFG/.installed")

echo "run 1b: same unmet conditions again -> keys are not duplicated"
run 1 "$MISSING" bash "$PLUGDIR/install.sh"
has "still records the udev step" "DRY: sudo udevadm trigger --name-match=uinput"
check ".installed has no duplicates" [ "$(cat "$CFG/.installed")" = "$INSTALLED_1" ]

# ---------------------------------------------------------------- run 2
echo "run 2: piped again, everything in place"
: >"$STUB_LOG"
run 2 "$WRITABLE" bash -c "cat '$REPO/install.sh' | bash"
hasnt "no second plugin add" "plugin add"
has "updates instead" "DRY: omarchy plugin update smokinggnu83.daydream --yes"
hasnt "no second bar put" "bar put"
hasnt "no package install" "pkg add"
hasnt "no sudo" "DRY: sudo"
has "restarts the running service" "DRY: systemctl --user restart omarchy-daydream"
check ".installed unchanged" [ "$(cat "$CFG/.installed")" = "$INSTALLED_1" ]
no_sudo_invoked

# ---------------------------------------------------------------- runs 3 + 4
echo "run 3: bash <abs>/install.sh (Finish setup path)"
run 2 "$WRITABLE" bash "$PLUGDIR/install.sh"
hasnt "skips plugin add" "plugin add"
hasnt "skips plugin update" "plugin update"
has "says it runs from the plugin folder" "Running from the plugin folder"

echo "run 4: ./install.sh from inside the folder"
echo 2 >"$STUB_STATE"
OUT=$(cd "$PLUGDIR" && OMARCHY_DAYDREAM_UINPUT="$WRITABLE" ./install.sh 2>&1) || fail "./install.sh exited non-zero"
hasnt "skips plugin add" "plugin add"
hasnt "skips plugin update" "plugin update"
check ".installed still unchanged" [ "$(cat "$CFG/.installed")" = "$INSTALLED_1" ]

echo "run 5: a foreign regular file at the link path is left alone"
rm -f "$LINK"
echo "someone else's script" >"$LINK"
run 2 "$WRITABLE" bash "$PLUGDIR/install.sh"
has "warns about the file" "not overwriting"
check "file not a link" [ ! -L "$LINK" ]
check "file untouched" [ "$(cat "$LINK")" = "someone else's script" ]
rm -f "$LINK"
run 2 "$WRITABLE" bash "$PLUGDIR/install.sh"
check "link restored" [ "$(readlink "$LINK")" = "$PLUGDIR/bin/omarchy-daydream" ]

# ---------------------------------------------------------------- clone mode
# A git clone of the repo (as a user gets with `git clone --branch vX.Y.Z`),
# built from the working tree so it carries this install.sh.
CLONE="$SANDBOX/OmarchyDaydream"
mkdir -p "$CLONE"
tar -C "$REPO" --exclude=.git --exclude=.superpowers --exclude=__pycache__ \
  --exclude=.pytest_cache -cf - . | tar -C "$CLONE" -xf -
git -C "$CLONE" init -q -b main
git -C "$CLONE" add -A
git -C "$CLONE" -c user.name=t -c user.email=t@example.invalid commit -qm clone
git -C "$CLONE" remote add origin https://example.invalid/OmarchyDaydream.git
CLONE_SHA=$(git -C "$CLONE" rev-parse HEAD)

echo "run 6: ./install.sh from a git clone, fresh machine -> installs that commit"
: >"$STUB_LOG"
run 1 "$WRITABLE" bash "$CLONE/install.sh"
has "names the pinned commit" "Installing commit $CLONE_SHA from $CLONE"
has "adds the plugin from the clone" "DRY: omarchy plugin add $CLONE --enable --yes"
hasnt "never adds from the default repo" "plugin add $OMARCHY_DAYDREAM_REPO"
hasnt "no update from upstream" "plugin update"
has "points the copy at the clone's upstream" "DRY: git -C $PLUGDIR remote set-url origin https://example.invalid/OmarchyDaydream.git"
has "re-execs from the installed copy" "Continuing from $PLUGDIR/install.sh"
hasnt "no checkout warning" "uncommitted changes"

echo "run 7: ./install.sh from a shallow tag clone, already installed -> folder replaced at that commit"
# Real git: the installed copy is a full clone with an origin; the user's
# clone is `git clone --branch <tag> --depth 1`, which has shallow roots.
git -C "$CLONE" tag v9.9.9
git -C "$PLUGDIR" init -q -b main
git -C "$PLUGDIR" add -A
git -C "$PLUGDIR" -c user.name=t -c user.email=t@example.invalid commit -qm old
git -C "$PLUGDIR" remote add origin https://example.invalid/installed-from.git
echo "old copy" >"$PLUGDIR/.old-marker"
git -C "$PLUGDIR" add -A
git -C "$PLUGDIR" -c user.name=t -c user.email=t@example.invalid commit -qm marker
SHALLOW="$SANDBOX/shallow"
git clone -q --branch v9.9.9 --depth 1 "file://$CLONE" "$SHALLOW" 2>/dev/null
run 2 "$WRITABLE" bash "$SHALLOW/install.sh"
has "names the pinned commit" "Installing commit $CLONE_SHA from $SHALLOW"
has "reports the new commit" "is now at $CLONE_SHA"
check "installed copy is at the clone's commit" [ "$(git -C "$PLUGDIR" rev-parse HEAD)" = "$CLONE_SHA" ]
check "old files are gone" [ ! -e "$PLUGDIR/.old-marker" ]
check "keeps the old origin" [ "$(git -C "$PLUGDIR" remote get-url origin)" = "https://example.invalid/installed-from.git" ]
check "no staging folders left" [ -z "$(find "$HOME/.config/omarchy/plugins" -maxdepth 1 -name '.*' -print -quit)" ]
hasnt "no plugin add" "plugin add"
hasnt "no update from upstream" "plugin update"
has "carries on from the installed copy" "Continuing from $PLUGDIR/install.sh"

echo "run 7b: local edits in the installed copy stop the replace"
echo "# edit" >>"$PLUGDIR/README.md"
echo 2 >"$STUB_STATE"
if OUT=$(cd "$SANDBOX" && OMARCHY_DAYDREAM_UINPUT="$WRITABLE" bash "$SHALLOW/install.sh" 2>&1); then
  fail "should refuse to replace a folder with local changes"
else
  has "explains the local changes" "has local changes"
fi
git -C "$PLUGDIR" checkout -q -- README.md

echo "run 8: a clone with uncommitted edits warns"
echo "# local edit" >>"$CLONE/README.md"
run 1 "$WRITABLE" bash "$CLONE/install.sh"
has "warns about uncommitted changes" "has uncommitted changes; they will not be installed"
git -C "$CLONE" checkout -q -- README.md

echo "run 9: a copy that is not a git clone is refused"
NOGIT="$SANDBOX/nogit"
mkdir -p "$NOGIT"
tar -C "$CLONE" --exclude=.git -cf - . | tar -C "$NOGIT" -xf -
echo 1 >"$STUB_STATE"
if OUT=$(cd "$SANDBOX" && OMARCHY_DAYDREAM_UINPUT="$WRITABLE" bash "$NOGIT/install.sh" 2>&1); then
  fail "non-clone copy should be refused"
else
  has "explains how to get a clone" "is not a git clone"
fi
hasnt "nothing added" "plugin add"

echo "run 10: a copy inside some other git repo is refused too"
git -C "$SANDBOX" init -q
if OUT=$(cd "$SANDBOX" && OMARCHY_DAYDREAM_UINPUT="$WRITABLE" bash "$NOGIT/install.sh" 2>&1); then
  fail "copy inside another repo should be refused"
else
  has "does not use the enclosing repo" "is not a git clone"
fi
rm -rf "$SANDBOX/.git"

# ---------------------------------------------------------------- uninstall
echo "uninstall: keeps config"
: >"$STUB_LOG"
echo '{}' >"$CFG/config.json"
run 2 "$WRITABLE" bash "$PLUGDIR/uninstall.sh"
has "stops the service" "DRY: systemctl --user disable --now omarchy-daydream"
check "unit removed" [ ! -e "$UNIT" ]
check "link removed" [ ! -e "$LINK" ]
check "no dangling link" [ ! -L "$LINK" ]
has "takes the widget off the bar" "DRY: omarchy plugin disable smokinggnu83.daydream"
has "removes the plugin" "DRY: omarchy plugin remove smokinggnu83.daydream --yes"
has "removes the udev rule it added" "DRY: sudo rm -f /etc/udev/rules.d/70-omarchy-daydream-uinput.rules"
has "bluetooth hint" "sudo systemctl disable --now bluetooth"
hasnt "never disables bluetooth itself" "DRY: sudo systemctl disable"
has "package hint" "sudo pacman -Rs python-bleak python-evdev"
check "config kept" [ -f "$CFG/config.json" ]
hasnt "no BlueZ hint without a paired address" "bluetoothctl remove"
no_sudo_invoked

echo "uninstall --purge: removes config; no udev rule recorded -> none removed"
printf 'bluetooth_enabled=1\n' >"$CFG/.installed"
echo '{"enabled": true, "address": "AA:BB:CC:DD:EE:FF"}' >"$CFG/config.json"
: >"$STUB_LOG"
run 2 "$WRITABLE" bash "$PLUGDIR/uninstall.sh" --purge
hasnt "no udev removal without the key" "rules.d"
check "config removed" [ ! -e "$CFG" ]
has "BlueZ device hint (read before purging)" "bluetoothctl remove AA:BB:CC:DD:EE:FF"
hasnt "never removes the BlueZ device itself" "DRY: bluetoothctl"
no_sudo_invoked

echo
if ((FAILS)); then
  echo "FAILED: $FAILS check(s)"
  exit 1
fi
echo "all install checks passed"
