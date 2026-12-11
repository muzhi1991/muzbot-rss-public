#!/usr/bin/env bash
set -euo pipefail
cache="${1:?Archive cache directory required}"
dest="${2:?Model directory required}"
archive="$cache/en-zh.argosmodel"
digest=433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab
verified() { printf '%s  %s\n' "$digest" "$1" | sha256sum --check --status; }
mkdir -p "$cache" "$dest/model"
if [[ ! -f "$archive" ]] || ! verified "$archive"; then
    tmp="$(mktemp "$cache/.en-zh.XXXXXX")"
    trap 'rm -f -- "$tmp"' EXIT
    curl --silent --show-error --fail --location --max-redirs 3 --max-time 100 \
        --retry 2 --retry-max-time 120 --max-filesize 100000000 \
        --proto '=https' --proto-redir '=https' \
        https://argos-net.com/v1/translate-en_zh-1_9.argosmodel -o "$tmp"
    verified "$tmp" || { echo "English-to-Chinese model failed checksum verification." >&2; exit 1; }
    mv -f -- "$tmp" "$archive"
fi
for member in sentencepiece.model model/config.json model/shared_vocabulary.json model/model.bin; do
    unzip -p "$archive" "translate-en_zh-1_9/$member" > "$dest/$member"
done
