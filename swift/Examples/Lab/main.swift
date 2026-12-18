// The eight lessons of the documentation, the sweep over small graphs and the tree stress run.
import CZlib
import Foundation
import Stateright

struct Usage: Error, CustomStringConvertible {
    let description: String
}

struct Lab {
    let lesson: String
    let n: Int
    let bug: Bool

    static func majority(_ bits: Int) -> Bool {
        (bits & 7).nonzeroBitCount >= 2
    }

    static func checksum(_ damaged: Bool) -> UInt {
        let payload = Array((damaged ? "commiu" : "commit").utf8)
        return UInt(crc32(0, payload, uInt(payload.count)))
    }

    func safe(_ s: Int) throws -> Bool {
        switch lesson {
        case "counter":
            return s <= 3
        case "mutex":
            return s != 3
        case "delivery":
            return s != 2
        case "election":
            return !(Lab.majority(s) && Lab.majority(s >> 3))
        case "commit":
            return ((s & 48) == 0 || (s & 192) == 0) && ((s & 48) == 0 || (s & 3) == 3)
        case "consensus":
            return !((s & 64) != 0 && (s & 128) != 0)
        case "framing":
            return (s & 32) == 0
        case "repair":
            return s != 3
        case "graph":
            return s != 2
        case "stress":
            return s < n
        default:
            throw Usage(description: "unknown lesson \(lesson)")
        }
    }

    func goal(_ s: Int) throws -> Bool {
        switch lesson {
        case "counter":
            return s == 3
        case "mutex":
            return s == 2
        case "delivery":
            return s == 1
        case "election":
            return Lab.majority(s) || Lab.majority(s >> 3)
        case "commit":
            return (s & 48) == 48 || (s & 192) == 192
        case "consensus":
            return (s & 192) != 0
        case "framing":
            return (s & 16) != 0
        case "repair":
            return s == 2
        case "graph":
            return s == 2
        case "stress":
            return s == n - 1
        default:
            throw Usage(description: "unknown lesson \(lesson)")
        }
    }

    func successors(_ s: Int) -> [Transition<Int>] {
        var row: [Transition<Int>] = []
        func emit(_ action: String, _ to: Int) {
            row.append((action, to))
        }
        switch lesson {
        case "counter":
            // A fourth increment is an off-by-one fault.
            if s < 3 || (bug && s == 3) {
                emit("+increment", s + 1)
            }
        case "mutex":
            // Bits 0 and 1 are the critical-section occupants.
            if s == 0 || (bug && s == 2) {
                emit("enter A", s | 1)
            }
            if s == 0 || (bug && s == 1) {
                emit("+enter B", s | 2)
            }
            if (s & 1) != 0 {
                emit("+leave A", s ^ 1)
            }
            if (s & 2) != 0 {
                emit("leave B", s ^ 2)
            }
        case "delivery":
            // Lost packets leave the sender ready to retry.
            if s == 0 {
                emit("drop", 0)
                emit("+deliver", 1)
                if bug {
                    emit("accept stale ack", 2)
                }
            }
        case "election":
            // A and B have one vote bit per voter. A double vote can elect both.
            for i in 0..<3 {
                if (s & (9 << i)) == 0 || bug {
                    if (s & (1 << i)) == 0 {
                        emit("+vote A", s | (1 << i))
                    }
                    if (s & (8 << i)) == 0 {
                        emit("+vote B", s | (8 << i))
                    }
                }
            }
        case "commit":
            // Two-phase commit. Ready bits 1/2, durable decision 4/8.
            // Participants log commit at 16/32 or abort at 64/128.
            // The coordinator may crash once (256), then recover (512).
            if (s & 256) != 0 {
                if bug && (s & 4) != 0 {
                    emit("+forget decision", (s ^ 260) | 520)
                } else {
                    emit("+recover log", (s ^ 256) | 512)
                }
            } else {
                if (s & 512) == 0 {
                    emit("crash", s | 256)
                }
                if (s & 12) == 0 {
                    for i in 0..<2 {
                        if (s & (1 << i)) == 0 {
                            emit("+prepare", s | (1 << i))
                        }
                    }
                    if (s & 3) == 3 {
                        emit("+log commit", s | 4)
                    }
                    emit("+log abort", s | 8)
                } else {
                    for i in 0..<2 {
                        if (s & (80 << i)) == 0 {
                            emit("lose decision", s)
                            if (s & 4) != 0 {
                                emit("+commit", s | (16 << i))
                            } else {
                                emit("+abort", s | (64 << i))
                            }
                        }
                    }
                }
            }
        case "consensus":
            // Single-decree consensus. Two ballots, three acceptors.
            // Ballot 1 proposes zero. Ballot 2 reads one of three quorums,
            // then proposes one only if that quorum saw no accepted zero.
            // Low 3 bits retain ballot 1 history. Bits 3..5 count ballot 2.
            // Bits 6/7 are learned values, 8/9 identify the new proposal.
            if (s & 768) == 0 {
                for i in 0..<3 {
                    if (s & (1 << i)) == 0 {
                        emit("+accept zero", s | (1 << i))
                    }
                    if (s & (7 ^ (1 << i))) == 0 || bug {
                        emit("+prepare one", s | 512)
                    } else {
                        emit("+inherit zero", s | 256)
                    }
                }
            } else {
                for i in 0..<3 {
                    if (s & (8 << i)) == 0 {
                        emit("+accept second", s | (8 << i))
                    }
                }
            }
            if Lab.majority(s) && (s & 64) == 0 {
                emit("+learn first", s | 64)
            }
            if Lab.majority(s >> 3) && (s & 192) != 192 {
                if (s & 256) != 0 && (s & 64) == 0 {
                    emit("+learn zero", s | 64)
                }
                if (s & 512) != 0 && (s & 128) == 0 {
                    emit("+learn one", s | 128)
                }
            }
        case "framing":
            // Stop-and-wait over a lossy link with a real CRC32 implementation.
            // Frame in flight 1, damaged 2, received 4, ack in flight 8, done 16,
            // wrong bytes delivered 32, partition 64, healed 128.
            if (s & 16) == 0 {
                if (s & 64) != 0 {
                    emit("+heal link", (s ^ 64) | 128)
                } else {
                    if (s & 128) == 0 {
                        emit("partition", s | 64)
                    }
                    if (s & 8) != 0 {
                        emit("drop ack", s ^ 8)
                        emit("+receive ack", (s ^ 8) | 16)
                    } else if (s & 1) == 0 {
                        emit("+send frame", s | 1)
                    } else {
                        emit("lose frame", s & 252)
                        if (s & 2) == 0 {
                            emit("flip bit", s | 2)
                        }
                        if bug || Lab.checksum((s & 2) != 0) == Lab.checksum(false) {
                            if (s & 2) != 0 {
                                emit("+deliver corrupt", (s & 252) | 44)
                            } else {
                                emit("+deliver and ack", (s & 252) | 12)
                            }
                        } else {
                            emit("+reject CRC", s & 252)
                        }
                    }
                }
            }
        case "repair":
            // The receiver must acknowledge retries without applying a write twice.
            if s == 0 {
                emit("+apply", 1)
            }
            if s == 1 {
                emit("+ack", 2)
                if bug {
                    emit("apply duplicate", 3)
                } else {
                    emit("resend ack", 1)
                }
            }
        case "graph":
            for i in 0..<3 where (n & (1 << (3 * s + i))) != 0 {
                emit(i == 2 ? "+goal" : "move", i)
            }
        case "stress":
            // A bounded binary tree avoids deep recursion in the host.
            for i in 0..<2 where 2 * s + i + 1 < n {
                emit("branch", 2 * s + i + 1)
            }
        default:
            break
        }
        return row
    }

    func run(_ backend: Backend, _ mode: Mode) throws {
        let model = Model(initial: [0], next: successors)
        var properties: [Property<Int>] = [.invariant("safe", safe)]
        if lesson != "stress" {
            let finish = Formula<Int>.atom("goal", goal).eventually()
            let work = Formula<Int>.step("work") { _, action, _ in action.hasPrefix("+") }
            properties += [
                .reachable("possible", goal),
                .ltl("live", finish),
                .ltl("weak", finish, .weak(work)),
                .ltl("strong", finish, .strong(work)),
            ]
        }
        let report = try model.check(properties, options: Options(backend: backend, mode: mode))
        guard let graph = report.complete else {
            throw Usage(description: "the exploration did not complete")
        }
        var line = "\(n) \(mode.rawValue) \(graph.states) \(graph.edges) \(graph.depth)"
        for result in report.results {
            if let trace = result.trace { try model.replay(trace, mode: mode) }
            line += " \(result.name)=\(result.verdict.rawValue)"
        }
        print(line)
    }
}

do {
    let arguments = Array(CommandLine.arguments.dropFirst())
    let lesson = arguments.count > 0 ? arguments[0] : "counter"
    guard let backend = Backend(rawValue: arguments.count > 1 ? arguments[1] : "both") else {
        throw Usage(description: "unknown backend")
    }
    guard let n = Int(arguments.count > 2 ? arguments[2] : "0") else {
        throw Usage(description: "invalid number")
    }
    if lesson == "graph" {
        for i in 0..<(n == 0 ? 512 : n) {
            for mode in Mode.allCases {
                try Lab(lesson: lesson, n: i, bug: false).run(backend, mode)
            }
        }
    } else {
        try Lab(lesson: lesson, n: n, bug: n == 1).run(backend, .terminal)
    }
} catch {
    // An error thrown at the top level would end the process with a signal instead of an exit status.
    FileHandle.standardError.write(Data("\(error)\n".utf8))
    exit(1)
}
