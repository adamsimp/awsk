#!/bin/sh
# Symlink the awsk function and completions into your fish config.
# Usage: ./install.sh          install
#        ./install.sh --uninstall
set -eu
repo="$(cd "$(dirname "$0")" && pwd)"
fish_dir="${XDG_CONFIG_HOME:-$HOME/.config}/fish"
for kind in functions completions; do
  link="$fish_dir/$kind/awsk.fish"
  if [ "${1:-}" = "--uninstall" ]; then
    if [ -L "$link" ]; then rm "$link" && echo "removed $link"; fi
    continue
  fi
  if [ -e "$link" ] && [ ! -L "$link" ]; then
    echo "skipping $link: a real file is there, move it first" >&2
    continue
  fi
  mkdir -p "$fish_dir/$kind"
  ln -sfn "$repo/fish/$kind/awsk.fish" "$link"
  echo "linked $link"
done
