#!/usr/bin/env bash
# Installs direnv + nix-direnv for the container user, hooks them into the
# shells and pre-builds the flake dev shell so the first `cd` is instant.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

nix profile install nixpkgs#direnv nixpkgs#nix-direnv

profile_bin="$HOME/.nix-profile/bin"

mkdir -p "$HOME/.config/direnv"
cat > "$HOME/.config/direnv/direnvrc" <<RC
source "$HOME/.nix-profile/share/nix-direnv/direnvrc"
RC

for rc in "$HOME/.bashrc" "$HOME/.zshrc"; do
  [ -f "$rc" ] || continue
  shell="$(basename "$rc" | sed 's/^\.//; s/rc$//')"
  grep -q 'direnv hook' "$rc" || cat >> "$rc" <<HOOK

# direnv (added by .devcontainer/post-create.sh)
export PATH="$profile_bin:\$PATH"
eval "\$($profile_bin/direnv hook $shell)"
HOOK
done

"$profile_bin/direnv" allow .
# Build the dev shell (and the .venv created by its shellHook) once now.
"$profile_bin/direnv" exec . true
