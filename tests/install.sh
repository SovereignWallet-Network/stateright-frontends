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
classpath="$HOME/.m2/repository/org/anrgusc/stateright/0.3.0/stateright-0.3.0.jar:$HOME/.m2/repository/com/google/code/gson/gson/2.13.2/gson-2.13.2.jar"
javac -cp "$classpath" -d . "$root/java/Channel.java"
java -cp ".:$classpath" Channel stateright
kotlin="$HOME/.m2/repository/org/anrgusc/stateright-kotlin/0.3.0/stateright-kotlin-0.3.0.jar:$classpath"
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
    <PackageReference Include="Anrgusc.Stateright" Version="0.3.0" />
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
