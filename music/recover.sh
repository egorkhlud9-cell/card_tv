#!/bin/bash
# Keep the current sound path, mute and volume. Release the video decoder.
set -eu
cli="$HOME/.local/bin/zero-music"
"$cli" cover
"$cli" lite
"$cli" doctor
