#!/usr/bin/env bash
set -euo pipefail
ps=$(awk '$1=="POWERSHELL_VERSION" {print $3; exit}' Makefile)
native=$(awk '$1=="POWERSHELL_NATIVE_VERSION" {print $3; exit}' Makefile)
override=.github/release/powershell-tag-override.txt
if [[ -s "$override" ]]; then
    ps=$(head -n1 "$override" | tr -d '[:space:]')
fi
[[ "$ps" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Invalid PowerShell version" >&2; exit 1; }
if [[ ${1:-} == --version ]]; then
    echo "$ps"
    exit 0
fi
patches=("native-$native")
if [[ ${1:-} != --shared ]]; then
    patches+=("ppc64le-$ps" "s390x-$ps")
fi
for patch in "${patches[@]}"; do
    file="PowerShell/patch/powershell-$patch.patch"
    [[ -s "$file" ]] || { echo "Missing $file" >&2; exit 1; }
done
tar -tzf "PowerShell/patch/powershell-gen-$ps.tar.gz" >/dev/null
echo "powershell_version=$ps"
echo "powershell_native_version=$native"
