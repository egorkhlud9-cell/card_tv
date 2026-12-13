#!/usr/bin/env bash
# Small local native build. No toolchain or CPU-specific flags are hard-coded.
set -euo pipefail
out="${1:?output directory required}"
src="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$out"
out="$(cd -- "$out" && pwd)"
protocols=${WAYLAND_PROTOCOLS:-/usr/share/wayland-protocols/stable}
scan=${WAYLAND_SCANNER:-wayland-scanner}
cflags=(-O2 -Wall -Wextra -Wno-unused-parameter -std=c11 -fstack-protector-strong)
cc "${cflags[@]}" "$src/playout.c" -o "$out/zero-pcm" -pthread -lm -lpulse-simple -lpulse
for name in xdg-shell viewporter; do
    xml="$protocols/$name/$name.xml"
    "$scan" client-header "$xml" "$out/$name-client-protocol.h"
    "$scan" private-code "$xml" "$out/$name.c"
done
cc "${cflags[@]}" -fPIC -shared -Wl,-z,defs -I"$out" "$src/screen.c" "$src/film.c" \
   "$out/xdg-shell.c" "$out/viewporter.c" -o "$out/screen.so" -lwayland-client -lm -ldl
cc "${cflags[@]}" "$src/film-main.c" -L"$out" -Wl,-rpath,'$ORIGIN' -l:screen.so -o "$out/zero-film"
