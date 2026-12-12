#!/usr/bin/env bash
# Compatibility entry point for the old temporary PipeWire-only test.
set -eu
exec "$HOME/.local/bin/zero-music" pipewire
