// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "Stateright",
    platforms: [.macOS("10.15.4")],
    products: [
        .library(name: "Stateright", targets: ["Stateright"])
    ],
    targets: [
        .target(name: "Stateright"),
        .executableTarget(name: "Channel", dependencies: ["Stateright"], path: "Examples/Channel"),
        // The lab programs call zlib. The library itself depends on Foundation only.
        .systemLibrary(name: "CZlib", path: "Examples/CZlib"),
        .executableTarget(name: "Lab", dependencies: ["Stateright", "CZlib"], path: "Examples/Lab"),
        .testTarget(name: "StaterightTests", dependencies: ["Stateright"]),
    ]
)
