#!/usr/bin/env bash
# Run from a clean checkout after Maven install and the offline site build.
set -euo pipefail
version=$(cat VERSION)
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
mkdir -p dist
for license in c/LICENSE cpp/LICENSE go/LICENSE python/LICENSE javascript/LICENSE java/src/main/resources/META-INF/LICENSE \
  csharp/LICENSE swift/LICENSE kotlin/src/main/resources/META-INF/LICENSE; do
  cmp LICENSE "$license"
done
python3 -m pip wheel --no-deps ./python -w dist/
npm pack ./javascript --pack-destination dist/
cp "java/target/stateright-$version.jar" dist/
cp java/pom.xml "dist/stateright-$version.pom"
cp "kotlin/target/stateright-kotlin-$version.jar" dist/
cp kotlin/pom.xml "dist/stateright-kotlin-$version.pom"
DOTNET_CLI_TELEMETRY_OPTOUT=1 dotnet pack csharp/Stateright -c Release --nologo -v quiet --artifacts-path bin/csharp -o dist/
git archive --format=tar.gz --output="dist/stateright-c-$version.tar.gz" HEAD c/
git archive --format=tar.gz --output="dist/stateright-cpp-$version.tar.gz" HEAD c/ cpp/
git archive --format=tar.gz --output="dist/stateright-go-$version.tar.gz" HEAD go/
git archive --format=tar.gz --output="dist/stateright-swift-$version.tar.gz" HEAD swift/
test -s "dist/stateright_frontends-$version-py3-none-any.whl"
test -s "dist/anrgusc-stateright-$version.tgz"
test -s "dist/Anrgusc.Stateright.$version.nupkg"
test -s site/index.html
python3 -m zipfile -c "dist/stateright-docs-$version.zip" site
python3 -m zipfile -t "dist/stateright-docs-$version.zip"
