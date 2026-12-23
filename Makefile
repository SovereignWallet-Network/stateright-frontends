.PHONY: all engine workers demo test check retry
export SR_ENGINE := $(CURDIR)/engine/target/release/stateright-engine
export SR_WORKERS := $(CURDIR)/bin

all: engine workers

engine:
	cargo build --locked --release --manifest-path engine/Cargo.toml

workers:
	mkdir -p bin
	cd go && go build -tags raft35 -o ../bin/raft35 ./examples/raft/worker
	cd go && go build -o ../bin/raft36 ./examples/raft/worker

retry: engine
	go -C go run ./examples/retry

demo: all
	go -C go run ./examples/raft

test: all
	go -C go test -count=1 ./...

check: test test-upstream compare
	cargo fmt --manifest-path engine-upstream/Cargo.toml --check
	cargo clippy --locked --release --manifest-path engine-upstream/Cargo.toml -- -D warnings
	go -C go vet ./...
	go -C go vet -tags raft35 ./examples/raft/worker
	cargo fmt --manifest-path engine/Cargo.toml --check
	cargo clippy --locked --release --manifest-path engine/Cargo.toml -- -D warnings
	test -z "$$(gofmt -l .)"

UPSTREAM := $(CURDIR)/engine-upstream/target/release/stateright-upstream
.PHONY: upstream demo-upstream retry-upstream test-upstream compare

upstream:
	cargo build --locked --release --manifest-path engine-upstream/Cargo.toml

retry-upstream: upstream
	SR_ENGINE="$(UPSTREAM)" go -C go run ./examples/retry

demo-upstream: upstream workers
	SR_ENGINE="$(UPSTREAM)" go -C go run ./examples/raft -recovery

test-upstream: upstream workers
	SR_ENGINE="$(UPSTREAM)" go -C go test -count=1 ./...

compare: all upstream
	SR_COMPARE="$(UPSTREAM)" go -C go test -count=1 -v -run '^TestCompare' . ./examples/raft

# Put both independently built binaries first for frontend examples and tests.
export PATH := $(CURDIR)/engine/target/release:$(CURDIR)/engine-upstream/target/release:$(PATH)
JAVAC ?= javac
GSON ?= $(CURDIR)/bin/gson.jar
export GSON
# C#, Swift and Kotlin build into bin/ like the other examples. No package is restored or fetched.
DOTNET ?= dotnet
SWIFT ?= swift
KOTLINC ?= kotlinc
DOTNET_FLAGS := --artifacts-path bin/csharp --disable-build-servers --nologo -v quiet
export DOTNET_CLI_TELEMETRY_OPTOUT ?= 1
.PHONY: engines examples conformance unit sanitize benchmark ci
engines: engine upstream

GSON_PATH := com/google/code/gson/gson/2.13.2/gson-2.13.2.jar
GSON_SHA256 := dd0ce1b55a3ed2080cb70f9c655850cda86c206862310009dcb5e5c95265a5e0
$(CURDIR)/bin/gson.jar:
	mkdir -p bin
	@set -eu; trap 'rm -f "$@.tmp"' EXIT; \
	verified() { echo "$(GSON_SHA256)  $$1" | sha256sum -c -; }; \
	cached="$$HOME/.m2/repository/$(GSON_PATH)"; \
	if test -f "$$cached" && cp "$$cached" "$@.tmp" && verified "$@.tmp"; then \
		mv "$@.tmp" "$@"; exit 0; \
	fi; \
	for repo in https://repo.maven.apache.org/maven2 https://maven-central.storage-download.googleapis.com/maven2; do \
		if curl -fsSL --max-time 45 "$$repo/$(GSON_PATH)" -o "$@.tmp" && verified "$@.tmp"; then \
			mv "$@.tmp" "$@"; exit 0; \
		fi; \
	done; \
	echo "Could not obtain a verified Gson jar. Set GSON to a local jar." >&2; exit 1

examples: engines $(GSON)
	mkdir -p bin
	go -C go build -o ../bin/channel ./examples/channel
	$(MAKE) -C c channel
	$(MAKE) -C cpp channel
	$(JAVAC) --release 17 -encoding UTF-8 -cp "$(GSON)" -d bin java/src/main/java/org/anrgusc/Stateright.java java/Channel.java java/Checks.java
	cd javascript && tsc --strict --target ES2022 --module NodeNext --rootDir . --outDir build retry.ts
	node javascript/build/retry.js
	$(DOTNET) build csharp/Channel -c Release $(DOTNET_FLAGS)
	$(SWIFT) build --package-path swift --scratch-path bin/swift -c release --product Channel
	$(KOTLINC) -jvm-target 17 -Xjdk-release=17 -cp "bin:$(GSON)" kotlin/src/main/kotlin/org/anrgusc/stateright/Stateright.kt kotlin/Channel.kt kotlin/Checks.kt -include-runtime -d bin/kotlin.jar

conformance: examples
	python3 tests/conformance.py

unit: examples
	python3 tests/ctlstar.py
	python3 tests/test_histories.py
	bash examples/prepare-vote/test.sh
	python3 -m unittest discover -s python
	node --test javascript/test.js
	java -cp "bin:$(GSON)" Checks
	$(CC) -std=c11 -Wall -Wextra -Werror c/test.c c/libstateright.a -ljson-c -o bin/test-c
	$(CXX) -std=c++17 -Wall -Wextra -Werror -Ic cpp/test.cpp c/libstateright.a -ljson-c -o bin/test-cpp
	bin/test-c
	bin/test-cpp
	$(DOTNET) build csharp/Checks -c Release $(DOTNET_FLAGS)
	$(DOTNET) bin/csharp/bin/Checks/release/Checks.dll
	$(SWIFT) test --package-path swift --scratch-path bin/swift -c release
	java -cp "bin/kotlin.jar:bin:$(GSON)" ChecksKt

DETECT_LEAKS ?= 1
SAN := -fsanitize=address,undefined -fno-omit-frame-pointer -g -O1 -no-pie
sanitize: engines
	mkdir -p bin
	$(CC) $(SAN) -std=c11 -c c/stateright.c -o bin/instrumented.o
	$(CC) $(SAN) -std=c11 c/test.c bin/instrumented.o -ljson-c -o bin/san-c
	$(CXX) $(SAN) -std=c++17 -Ic cpp/test.cpp bin/instrumented.o -ljson-c -o bin/san-cpp
	ASAN_OPTIONS=detect_leaks=$(DETECT_LEAKS) UBSAN_OPTIONS=halt_on_error=1 bin/san-c
	ASAN_OPTIONS=detect_leaks=$(DETECT_LEAKS) UBSAN_OPTIONS=halt_on_error=1 bin/san-cpp

benchmark: examples
	python3 benchmarks/run.py

ci: check unit conformance sanitize

.PHONY: react
react: engines
	cd examples/react && npm ci --no-audit --no-fund && npm test

.PHONY: labs lessons exhaustive randomized tlc
labs: engines $(GSON)
	mkdir -p bin
	$(MAKE) -C c
	$(CC) -O2 -std=c11 -Wall -Wextra -Werror c/lab.c c/libstateright.a -ljson-c -lz -o bin/lab-c
	$(CXX) -O2 -std=c++17 -Wall -Wextra -Werror -Ic cpp/lab.cpp c/libstateright.a -ljson-c -lz -o bin/lab-cpp
	go -C go build -o ../bin/lab ./examples/lab
	$(JAVAC) --release 17 -encoding UTF-8 -cp "$(GSON)" -d bin java/src/main/java/org/anrgusc/Stateright.java java/Lab.java
	$(DOTNET) build csharp/Lab -c Release $(DOTNET_FLAGS)
	$(SWIFT) build --package-path swift --scratch-path bin/swift -c release --product Lab
	$(KOTLINC) -jvm-target 17 -Xjdk-release=17 -cp "bin:$(GSON)" kotlin/src/main/kotlin/org/anrgusc/stateright/Stateright.kt kotlin/Lab.kt -include-runtime -d bin/lab-kotlin.jar

lessons: labs
	python3 tests/labs.py
exhaustive: labs
	python3 tests/labs.py --graphs 512
randomized: engines
	python3 tests/oracle.py --count 10000
TLC_JAR ?= bin/tla2tools.jar
bin/tla2tools.jar:
	mkdir -p bin
	curl -fsSL https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar -o $@.tmp
	echo "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88  $@.tmp" | sha256sum -c -
	mv $@.tmp $@
tlc: engines $(TLC_JAR)
	python3 tests/tlc.py "$(TLC_JAR)"

.PHONY: controls scale
controls: labs
	cargo build --locked --release --manifest-path engine/Cargo.toml --example tree
	cargo build --locked --release --manifest-path engine-upstream/Cargo.toml --example tree
scale: controls
	python3 benchmarks/scale.py

.PHONY: faults verify
faults: engines
	python3 tests/faults.py
verify: ci exhaustive randomized faults tlc

.PHONY: docs
docs: engines
	python3 docs/build.py

# TLA+ frontend. It builds separately from the engines.
.PHONY: tla tla-check tla-tlc
tla:
	cargo build --locked --release --manifest-path tla/Cargo.toml
tla-check:
	cargo fmt --manifest-path tla/Cargo.toml --check
	cargo clippy --locked --release --all-targets --manifest-path tla/Cargo.toml -- -D warnings
	cargo test --locked --release --manifest-path tla/Cargo.toml
tla-tlc: tla $(TLC_JAR)
	python3 tla/tests/compare_tlc.py tla/target/release/stateright-tla "$(TLC_JAR)" 100
