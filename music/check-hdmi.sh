#!/bin/bash
# Read status without creating sinks, emitting test audio or changing volume.
set -eu
cli="$HOME/.local/bin/zero-music"
if ! "$cli" status 2>/dev/null; then
    "$cli" doctor
fi
