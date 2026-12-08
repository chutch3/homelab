#!/usr/bin/env bash
# Run on a host with both this checkout and the destination filesystem available.
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
destination=/mnt/iscsi/app-data/authentik/blueprints
apply=false
temporary_file=

usage() {
    cat <<'EOF'
Usage: copy-blueprints.sh [--dry-run | --apply] [--destination DIRECTORY]

Preview changes by default. --apply copies native YAML files from the sibling
blueprints/ directory using atomic file replacement. Authentik may immediately
apply files placed in its watched directory. No deployment or restart is run.

The destination must already exist. Paths under /mnt/iscsi must be on mounted
OCFS2 storage. --destination supports an existing local directory for testing.
Unchanged files are skipped; destination-only files are never deleted.
EOF
}

fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }

while (($#)); do
    case "$1" in
        --apply) apply=true; shift ;;
        --dry-run) apply=false; shift ;;
        --destination)
            (($# >= 2)) || fail '--destination requires a directory'
            destination=$2
            shift 2
            ;;
        --help|-h) usage; exit 0 ;;
        *) usage >&2; fail "Unknown argument: $1" ;;
    esac
done

[[ -d "$destination" && ! -L "$destination" ]] || fail "Destination must be an existing, non-symlink directory: $destination"
requested_destination=$destination
destination=$(cd -- "$destination" && pwd -P)
if [[ "$requested_destination" == /mnt/iscsi/* || "$destination" == /mnt/iscsi/* ]]; then
    filesystem=$(findmnt --noheadings --output FSTYPE --target "$destination")
    [[ "$filesystem" == ocfs2 ]] || fail "Shared storage is not mounted as OCFS2 at $destination"
fi
source_directory=$(cd -- "$script_dir/blueprints" && pwd -P)
[[ "$destination" != "$source_directory" ]] || fail 'Source and destination must be different directories'

shopt -s nullglob
sources=("$source_directory/"*.yaml "$source_directory/"*.yml)
((${#sources[@]})) || fail "No blueprint YAML files found in $source_directory"

# Check all paths before writing any file. Authentik, not this script, validates
# the blueprint models; use the validation suite and isolated Authentik first.
for source in "${sources[@]}"; do
    [[ -f "$source" && -s "$source" && ! -L "$source" ]] || fail "Source must be a nonempty regular file: $source"
    target="$destination/${source##*/}"
    [[ ! -L "$target" ]] || fail "Refusing symlink destination: $target"
    [[ ! -e "$target" || -f "$target" ]] || fail "Destination is not a regular file: $target"
done

cleanup() {
    if [[ -n "$temporary_file" ]]; then
        rm -f -- "$temporary_file"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if "$apply"; then
    # Serialize cooperating copy processes. This dotfile is not a blueprint.
    lock_file="$destination/.copy-blueprints.lock"
    [[ ! -L "$lock_file" ]] || fail "Refusing symlink lock file: $lock_file"
    exec 9>>"$lock_file"
    flock --exclusive 9
fi

for source in "${sources[@]}"; do
    target="$destination/${source##*/}"
    if [[ -f "$target" ]] && cmp --silent -- "$source" "$target"; then
        printf 'Unchanged: %s\n' "$target"
        continue
    fi
    if ! "$apply"; then
        printf 'Would copy: %s -> %s\n' "$source" "$target"
        continue
    fi
    # The temporary file has no YAML suffix. Rename within the destination
    # filesystem ensures the watcher sees a complete file, not a partial copy.
    temporary_file=$(mktemp "$destination/.blueprint-copy.XXXXXX")
    cp -- "$source" "$temporary_file"
    chmod 0644 "$temporary_file"
    mv -fT -- "$temporary_file" "$target"
    temporary_file=
    # Authentik 2026.5 watches create/modify events, but not paired rename
    # events. Notify discovery AFTER publication; the hidden marker is never
    # interpreted as a blueprint and is removed immediately.
    temporary_file=$(mktemp "$destination/.blueprint-refresh.XXXXXX")
    rm -f -- "$temporary_file"
    temporary_file=
    printf 'Copied: %s\n' "$target"
done

if "$apply"; then
    printf 'Copy complete. Verify blueprint application in Authentik; copying alone does not prove it succeeded.\n'
else
    printf 'Dry run only. Use --apply when ready to publish these files.\n'
fi
