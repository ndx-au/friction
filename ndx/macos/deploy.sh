#!/bin/bash
set -euo pipefail
root=${1:?Supply build directory}
app=$root/Friction.app
[[ ! -e $app ]] || { echo "Deployment target already exists" >&2; exit 1; }
export PATH="$root/sdk/arm64/bin:/usr/bin:/bin:/usr/sbin:/sbin"
ditto "$root/build/src/app/friction.app" "$app"
macdeployqt "$app"
# Match the supported plugin subset in src/scripts/build_mac.sh.
cd "$app/Contents"
rm -f Frameworks/{libQt5MultimediaWidgets.5.dylib,libQt5Svg.5.dylib}
rm -rf PlugIns/{bearer,iconengines,imageformats,mediaservice,printsupport,styles}
# Sign disposable builds only for local execution. Release signing is separate.
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"
[[ $(lipo -archs MacOS/friction) == arm64 ]]
otool -L MacOS/friction | tee "$root/linkage.txt"
shasum -a 256 MacOS/friction | tee "$root/binary.sha256"
