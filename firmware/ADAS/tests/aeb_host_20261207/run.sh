#!/usr/bin/env sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
for mode in 0 1; do
    "${CC:-cc}" -std=c11 -Wall -Wextra -Werror -DAEB_TTC_ACTUATION=$mode \
        -I"$here" -I"$root/Core/Inc" "$root/Core/Src/motor_control.c" \
        "$here/test_aeb.c" -o "$tmp/aeb_test"
    "$tmp/aeb_test"
done
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -DRADAR_ISOLATION_DIAGNOSTICS=1 \
    -I"$here" -I"$root/Core/Inc" "$root/Core/Src/motor_control.c" \
    "$here/test_isolation.c" -o "$tmp/isolation_test"
"$tmp/isolation_test"
python3 "$here/test_radar_isolation.py"
