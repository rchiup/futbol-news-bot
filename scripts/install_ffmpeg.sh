#!/usr/bin/env bash
# Install FFmpeg without letting a slow Ubuntu mirror use up the whole engine run.
# The .deb files are kept in a directory the workflow caches for each runner image.
set -uo pipefail
debs="${FFMPEG_DEBS:-$HOME/.cache/chao-ffmpeg}"
limit="${FFMPEG_TIMEOUT:-360}"

ready() { command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null; }

if ready; then exit 0; fi

if compgen -G "$debs/*.deb" >/dev/null; then
  if sudo dpkg -i "$debs"/*.deb >/dev/null && ready; then
    echo "FFmpeg installed from cached packages"
    exit 0
  fi
  echo "Cached FFmpeg packages did not install; downloading them again"
  sudo dpkg --remove --force-remove-reinstreq ffmpeg >/dev/null 2>&1
fi

rm -rf "$debs"
mkdir -p "$debs"
if sudo timeout -k 10 "$limit" bash -c '
  apt-get update -qq &&
  apt-get --fix-broken install -y -qq &&
  apt-get install -y -qq -o APT::Keep-Downloaded-Packages=true -o Dir::Cache::archives="$1" ffmpeg
' _ "$debs" >/dev/null && ready; then
  sudo rm -rf "$debs/partial" "$debs/lock"
  sudo chown -R "$(id -u):$(id -g)" "$debs"
  echo "FFmpeg installed from the Ubuntu mirror"
  exit 0
fi

# An incomplete download must not be cached for the next runs.
sudo rm -rf "$debs"
echo "::warning::FFmpeg could not be installed within ${limit}s; this run continues without videos"
exit 1
