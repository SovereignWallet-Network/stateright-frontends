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
        .testTarget(name: "StaterightTests", dependencies: ["Stateright"]),
    ]
)
