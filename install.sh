#!/bin/sh
# Install or update the Custom Pie Menu extension for Blender 4.2+ (macOS, Linux).
#
#   curl -fsSL https://raw.githubusercontent.com/Jurassik94/custom-pie-menu/main/install.sh | sh
#   sh install.sh --blender /path/to/blender
#   sh install.sh --zip ~/Downloads/CustomPieMenu-1.5.0.zip
#
# Default: adds the add-on's GitHub repository to Blender's extension repositories and
# installs the extension from it, so updates show up in Blender (Preferences > Get
# Extensions) and can also be applied by running this script again.
# Close Blender first: a running Blender would overwrite the installation when it quits.
set -eu

REPO_URL="https://github.com/Jurassik94/custom-pie-menu/releases/latest/download/index.json"
REPO_ID="custom_pie_menu_github"
PACKAGE_ID="custom_pie_menu"
BLENDER="${BLENDER:-}"
ZIP=""
FORCE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --blender) BLENDER="$2"; shift 2 ;;
        --zip) ZIP="$2"; shift 2 ;;
        --force) FORCE=1; shift ;;
        --repo-url) REPO_URL="$2"; shift 2 ;;  # for testing
        -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done

fail() { echo "Error: $*" >&2; exit 1; }

if [ -z "$BLENDER" ]; then
    for candidate in /Applications/Blender.app/Contents/MacOS/Blender "$HOME/Applications/Blender.app/Contents/MacOS/Blender"; do
        [ -x "$candidate" ] && BLENDER="$candidate" && break
    done
fi
if [ -z "$BLENDER" ] && command -v blender >/dev/null 2>&1; then BLENDER="$(command -v blender)"; fi
[ -n "$BLENDER" ] || fail 'Blender 4.2 or newer was not found. Use --blender /path/to/blender or set BLENDER.'
[ -e "$BLENDER" ] || fail "Blender not found: $BLENDER"
echo "Blender: $BLENDER"

if [ "$FORCE" -eq 0 ] && pgrep -x -i blender >/dev/null 2>&1; then
    fail 'Blender is running. Close every Blender window (it would overwrite the installation when it quits), then run this again, or pass --force.'
fi

# Never pass --factory-startup: Blender would save factory preferences over the user's.
run() { OUTPUT="$("$BLENDER" "$@" 2>&1)" || { echo "$OUTPUT" >&2; return 1; }; }

if [ -n "$ZIP" ]; then
    [ -f "$ZIP" ] || fail "ZIP not found: $ZIP"
    run --command extension install-file -r user_default -e "$ZIP" || fail 'Installation failed.'
    echo "$OUTPUT" | grep -q 'Installed' || { echo "$OUTPUT" >&2; fail 'Installation failed.'; }
    echo 'Custom Pie Menu installed from the ZIP and enabled.'
    exit 0
fi

run --command extension repo-list || fail 'Could not list Blender extension repositories.'
# The repository may also have been added by hand under another name: look for its URL.
if ! echo "$OUTPUT" | grep -qF "url: \"$REPO_URL\""; then
    run --command extension repo-add "$REPO_ID" --name 'Custom Pie Menu (GitHub)' --url "$REPO_URL" \
        || fail 'Could not add the Custom Pie Menu repository to Blender.'
    echo 'Added the Custom Pie Menu repository to Blender.'
fi

# Installed from this repository? (A copy installed from a ZIP lives in another repository.)
run --command extension list || fail 'Could not list installed extensions.'
INSTALLED="$(echo "$OUTPUT" | awk -v repo="$REPO_ID" -v pkg="$PACKAGE_ID" '
    /^Repository: / { current = ($0 ~ "\\(id=" repo) }
    current && $1 == pkg && $2 ~ /^\[installed/ { found = 1 }
    END { print found ? "yes" : "no" }')"

# --online-mode allows network access for this command only; the user's setting is unchanged.
if [ "$INSTALLED" = yes ]; then
    run --online-mode --command extension update -s || fail 'Update failed.'
    echo 'Custom Pie Menu is up to date.'
else
    run --online-mode --command extension install "$PACKAGE_ID" -s -e || fail 'Installation failed.'
    echo "$OUTPUT" | grep -q 'Installed' || { echo "$OUTPUT" >&2; fail 'Installation failed.'; }
    echo 'Custom Pie Menu installed and enabled. Start Blender and hold Ctrl+Shift+Q in the 3D Viewport.'
fi
