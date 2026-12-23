#!/usr/bin/env bash
# Run outside the checkout so source imports cannot mask packaging mistakes.
set -euo pipefail
root="$PWD"
dest=$(mktemp -d)
trap 'rm -rf "$dest"' EXIT
export PATH="$root/engine/target/release:$root/engine-upstream/target/release:$PATH"
make -C c install PREFIX="$dest/native"
make -C cpp install PREFIX="$dest/cxx"
python3 -m pip install --disable-pip-version-check --target "$dest/py" ./python
npm pack ./javascript --pack-destination "$dest" --silent
cd "$dest"
npm install --no-audit --no-fund --ignore-scripts ./*.tgz
cp "$root/javascript/channel.js" channel.mjs
node channel.mjs stateright
cp "$root/python/channel.py" .
PYTHONPATH="$dest/py" python3 channel.py stateright-tl
cc -std=c11 -Inative/include "$root/c/channel.c" -Lnative/lib -lstateright -ljson-c -o example-c
c++ -std=c++17 -Icxx/include "$root/cpp/channel.cpp" -Lcxx/lib -lstateright -ljson-c -o example-cpp
./example-c stateright
./example-cpp stateright-tl
go mod init example.org/smoke
go mod edit -replace "github.com/ANRGUSC/stateright-frontends/go=$root/go"
cp "$root/go/examples/retry/main.go" .
go mod tidy
go run .
# Resolve the exact versioned JAR and its transitive dependencies as a consumer.
# The repository starts empty by default. CI sets SMOKE_MAVEN_REPO to reuse cached
# third-party downloads. Our own artifact is removed first either way, so it can
# only come from the JAR and POM installed below.
version=$(cat "$root/VERSION")
repo="${SMOKE_MAVEN_REPO:-$dest/maven-repository}"
rm -rf "$repo/org/anrgusc/stateright"
jar="$root/java/target/stateright-$version.jar"
mvn --batch-mode -Dmaven.repo.local="$repo" \
    org.apache.maven.plugins:maven-install-plugin:3.1.2:install-file \
    -Dfile="$jar" -DpomFile="$root/java/pom.xml"
cat > pom.xml <<EOF
<project>
  <modelVersion>4.0.0</modelVersion>
  <groupId>example.org</groupId><artifactId>smoke</artifactId><version>1</version>
  <dependencies>
    <dependency>
      <groupId>org.anrgusc</groupId><artifactId>stateright</artifactId><version>$version</version>
    </dependency>
  </dependencies>
</project>
EOF
mvn --batch-mode -Dmaven.repo.local="$repo" \
    org.apache.maven.plugins:maven-dependency-plugin:3.8.1:build-classpath \
    -Dmdep.outputFile="$dest/java-classpath"
classpath=$(cat "$dest/java-classpath")
installed="$repo/org/anrgusc/stateright/$version/stateright-$version.jar"
[[ ":$classpath:" == *":$installed:"* ]]
cmp "$jar" "$installed"
javac -cp "$classpath" -d . "$root/java/Channel.java"
java -cp ".:$classpath" Channel stateright
kotlin="$HOME/.m2/repository/org/anrgusc/stateright-kotlin/$version/stateright-kotlin-$version.jar:$classpath"
kotlinc -cp "$kotlin" "$root/kotlin/Channel.kt" -include-runtime -d example-kotlin.jar
java -cp "example-kotlin.jar:$kotlin" ChannelKt stateright-tl
# The package is restored from the folder it was packed into, with a package cache of its own.
export DOTNET_CLI_TELEMETRY_OPTOUT=1
dotnet pack "$root/csharp/Stateright" -c Release --nologo -v quiet --artifacts-path "$dest/dotnet" -o "$dest/nuget"
mkdir example-csharp
cp "$root/csharp/Channel/Program.cs" example-csharp/
cat > example-csharp/example-csharp.csproj <<EOF
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net\$(BundledNETCoreAppTargetFrameworkVersion)</TargetFramework>
    <LangVersion>12.0</LangVersion>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <UseAppHost>false</UseAppHost>
    <RestoreSources>$dest/nuget</RestoreSources>
    <RestorePackagesPath>$dest/packages</RestorePackagesPath>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Anrgusc.Stateright" Version="$version" />
  </ItemGroup>
</Project>
EOF
dotnet run --project example-csharp -c Release -v quiet -- stateright
mkdir -p example-swift/Sources/example-swift
cp "$root/swift/Examples/Channel/main.swift" example-swift/Sources/example-swift/
cat > example-swift/Package.swift <<EOF
// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "example-swift",
    platforms: [.macOS("10.15.4")],
    dependencies: [.package(name: "Stateright", path: "$root/swift")],
    targets: [
        .executableTarget(
            name: "example-swift",
            dependencies: [.product(name: "Stateright", package: "Stateright")])
    ]
)
EOF
swift run --package-path example-swift example-swift stateright-tl
