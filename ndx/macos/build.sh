#!/bin/bash
# Build from committed objects, including submodules. No changes in the checkout.
set -euo pipefail
tools=$(cd "$(dirname "$0")" && pwd)
cd "${SOURCE:-$tools/../..}"
base=d91bdf40dda07b56979011ea22b84fdf8a2b7053
sha=e904d59c7af517573f21e0b9e42cd2edadf0f1ec7271493a5095269beaad3bcd
url=https://github.com/friction2d/friction-sdk/releases/download/v1.0.0/friction-sdk-1.0.0r7-macOS-arm64.tar.xz
revision=$(git rev-parse HEAD)
git merge-base --is-ancestor "$base" "$revision"
[[ $(wc -l < "$tools/pins") -eq 4 ]] || { echo "Expected four pins" >&2; exit 1; }
while read -r pin path; do
    if [[ $(git rev-parse "$revision:$path") != "$pin" ||
          $(git -C "$path" rev-parse HEAD) != "$pin" ]]; then
        echo "Submodule mismatch: $path (expected $pin)" >&2
        exit 1
    fi
done < "$tools/pins"
echo "Source $revision and all four submodules verified"
if [[ ${1:-} == --check ]]; then exit 0; fi
[[ $(uname -sm) == 'Darwin arm64' ]] || { echo "Native arm64 macOS required" >&2; exit 1; }
root=${1:?Supply a new absolute build directory}
[[ $root =~ ^/[A-Za-z0-9_./-]+$ && ! -e $root ]] || { echo "Choose a fresh absolute path without spaces" >&2; exit 1; }
mkdir "$root"
src=$root/source
sdk=$root/sdk/arm64
out=$root/build
mkdir "$src" "$root/sdk"
git archive "$revision" | tar xf - -C "$src"
while read -r pin path; do
    git -C "$path" archive "$pin" | tar xf - -C "$src/$path"
done < "$tools/pins"
if [[ ${QUALIFY:-1} == 1 ]]; then
    /usr/bin/python3 "$tools/../shared/install_probe.py" "$src/src/app/main.cpp"
fi
archive=${SDK_ARCHIVE:-$root/sdk.tar.xz}
if [[ -z ${SDK_ARCHIVE:-} ]]; then
    curl -fLsS --retry 3 -o "$archive" "$url"
fi
echo "$sha  $archive" | shasum -a 256 --check
tar xf "$archive" -C "$root/sdk"
# The upstream .pc files encode the SDK producer's absolute staging prefix.
for file in "$sdk"/lib/pkgconfig/lib{avcodec,avformat,avutil,swscale,swresample}.pc; do
    sed -i '' "s|/Users/rodlie/Developer/friction/sdk/arm64|$sdk|g" "$file"
done
export PATH="$sdk/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PKG_CONFIG_PATH="$sdk/lib/pkgconfig"
{
    echo "$revision"
    echo "QUALIFY=${QUALIFY:-1}"
    cat "$tools/pins"
    echo "$sha  $url"
    sw_vers
    xcrun --show-sdk-version
    clang --version
    cmake --version
    ninja --version
    qmake -v
    grep FFMPEG_VERSION "$sdk/include/libavutil/ffversion.h"
} | tee "$root/inputs.txt"
cmake -S "$src" -B "$out" -G Ninja \
    -DCMAKE_OSX_DEPLOYMENT_TARGET=15.0 -DCMAKE_OSX_ARCHITECTURES=arm64 \
    -DMAC_DEPLOY=ON -DGIT_COMMIT="${revision:0:8}" -DGIT_BRANCH=ndx \
    -DFRICTION_OFFICIAL_RELEASE=OFF -DCUSTOM_BUILD=ndx \
    -DBUILD_SKIA=OFF -DSKIA_LIB_PATH="$sdk/lib" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$sdk" \
    -DQSCINTILLA_INCLUDE_DIRS="$sdk/include" -DQSCINTILLA_LIBRARIES_DIRS="$sdk/lib"
cmake --build "$out" --parallel "${JOBS:-4}"
"$tools/deploy.sh" "$root"
if [[ ${QUALIFY:-1} == 1 ]]; then
    /usr/bin/python3 "$tools/verify.py" "$root"
fi
