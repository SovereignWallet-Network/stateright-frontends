// The eight lessons of the documentation, the sweep over small graphs and the tree stress run.
import java.util.zip.CRC32
import org.anrgusc.stateright.*

fun majority(bits: Int) = Integer.bitCount(bits and 7) >= 2

fun checksum(damaged: Boolean): Long {
    val crc = CRC32()
    crc.update((if (damaged) "commiu" else "commit").toByteArray(Charsets.US_ASCII))
    return crc.value
}

class Experiment(val lesson: String, val n: Int, val bug: Boolean) {
    fun safe(s: Int): Boolean =
        when (lesson) {
            "counter" -> s <= 3
            "mutex" -> s != 3
            "delivery" -> s != 2
            "election" -> !(majority(s) && majority(s shr 3))
            "commit" -> ((s and 48) == 0 || (s and 192) == 0) && ((s and 48) == 0 || (s and 3) == 3)
            "consensus" -> !((s and 64) != 0 && (s and 128) != 0)
            "framing" -> (s and 32) == 0
            "repair" -> s != 3
            "graph" -> s != 2
            "stress" -> s < n
            else -> throw IllegalArgumentException(lesson)
        }

    fun goal(s: Int): Boolean =
        when (lesson) {
            "counter" -> s == 3
            "mutex" -> s == 2
            "delivery" -> s == 1
            "election" -> majority(s) || majority(s shr 3)
            "commit" -> (s and 48) == 48 || (s and 192) == 192
            "consensus" -> (s and 192) != 0
            "framing" -> (s and 16) != 0
            "repair" -> s == 2
            "graph" -> s == 2
            "stress" -> s == n - 1
            else -> throw IllegalArgumentException(lesson)
        }

    fun successors(s: Int): List<Pair<String, Int>> {
        val row = mutableListOf<Pair<String, Int>>()
        fun emit(action: String, to: Int) {
            row += action to to
        }
        when (lesson) {
            "counter" -> {
                // A fourth increment is an off-by-one fault.
                if (s < 3 || (bug && s == 3)) {
                    emit("+increment", s + 1)
                }
            }
            "mutex" -> {
                // Bits 0 and 1 are the critical-section occupants.
                if (s == 0 || (bug && s == 2)) {
                    emit("enter A", s or 1)
                }
                if (s == 0 || (bug && s == 1)) {
                    emit("+enter B", s or 2)
                }
                if ((s and 1) != 0) {
                    emit("+leave A", s xor 1)
                }
                if ((s and 2) != 0) {
                    emit("leave B", s xor 2)
                }
            }
            "delivery" -> {
                // Lost packets leave the sender ready to retry.
                if (s == 0) {
                    emit("drop", 0)
                    emit("+deliver", 1)
                    if (bug) {
                        emit("accept stale ack", 2)
                    }
                }
            }
            "election" -> {
                // A and B have one vote bit per voter. A double vote can elect both.
                for (i in 0 until 3) {
                    if ((s and (9 shl i)) == 0 || bug) {
                        if ((s and (1 shl i)) == 0) {
                            emit("+vote A", s or (1 shl i))
                        }
                        if ((s and (8 shl i)) == 0) {
                            emit("+vote B", s or (8 shl i))
                        }
                    }
                }
            }
            "commit" -> {
                // Two-phase commit. Ready bits 1/2, durable decision 4/8.
                // Participants log commit at 16/32 or abort at 64/128.
                // The coordinator may crash once (256), then recover (512).
                if ((s and 256) != 0) {
                    if (bug && (s and 4) != 0) {
                        emit("+forget decision", (s xor 260) or 520)
                    } else {
                        emit("+recover log", (s xor 256) or 512)
                    }
                } else {
                    if ((s and 512) == 0) {
                        emit("crash", s or 256)
                    }
                    if ((s and 12) == 0) {
                        for (i in 0 until 2) {
                            if ((s and (1 shl i)) == 0) {
                                emit("+prepare", s or (1 shl i))
                            }
                        }
                        if ((s and 3) == 3) {
                            emit("+log commit", s or 4)
                        }
                        emit("+log abort", s or 8)
                    } else {
                        for (i in 0 until 2) {
                            if ((s and (80 shl i)) == 0) {
                                emit("lose decision", s)
                                if ((s and 4) != 0) {
                                    emit("+commit", s or (16 shl i))
                                } else {
                                    emit("+abort", s or (64 shl i))
                                }
                            }
                        }
                    }
                }
            }
            "consensus" -> {
                // Single-decree consensus. Two ballots, three acceptors.
                // Ballot 1 proposes zero. Ballot 2 reads one of three quorums,
                // then proposes one only if that quorum saw no accepted zero.
                // Low 3 bits retain ballot 1 history. Bits 3..5 count ballot 2.
                // Bits 6/7 are learned values, 8/9 identify the new proposal.
                if ((s and 768) == 0) {
                    for (i in 0 until 3) {
                        if ((s and (1 shl i)) == 0) {
                            emit("+accept zero", s or (1 shl i))
                        }
                        if ((s and (7 xor (1 shl i))) == 0 || bug) {
                            emit("+prepare one", s or 512)
                        } else {
                            emit("+inherit zero", s or 256)
                        }
                    }
                } else {
                    for (i in 0 until 3) {
                        if ((s and (8 shl i)) == 0) {
                            emit("+accept second", s or (8 shl i))
                        }
                    }
                }
                if (majority(s) && (s and 64) == 0) {
                    emit("+learn first", s or 64)
                }
                if (majority(s shr 3) && (s and 192) != 192) {
                    if ((s and 256) != 0 && (s and 64) == 0) {
                        emit("+learn zero", s or 64)
                    }
                    if ((s and 512) != 0 && (s and 128) == 0) {
                        emit("+learn one", s or 128)
                    }
                }
            }
            "framing" -> {
                // Stop-and-wait over a lossy link with a real CRC32 implementation.
                // Frame in flight 1, damaged 2, received 4, ack in flight 8, done 16,
                // wrong bytes delivered 32, partition 64, healed 128.
                if ((s and 16) == 0) {
                    if ((s and 64) != 0) {
                        emit("+heal link", (s xor 64) or 128)
                    } else {
                        if ((s and 128) == 0) {
                            emit("partition", s or 64)
                        }
                        if ((s and 8) != 0) {
                            emit("drop ack", s xor 8)
                            emit("+receive ack", (s xor 8) or 16)
                        } else if ((s and 1) == 0) {
                            emit("+send frame", s or 1)
                        } else {
                            emit("lose frame", s and 252)
                            if ((s and 2) == 0) {
                                emit("flip bit", s or 2)
                            }
                            if (bug || checksum((s and 2) != 0) == checksum(false)) {
                                if ((s and 2) != 0) {
                                    emit("+deliver corrupt", (s and 252) or 44)
                                } else {
                                    emit("+deliver and ack", (s and 252) or 12)
                                }
                            } else {
                                emit("+reject CRC", s and 252)
                            }
                        }
                    }
                }
            }
            "repair" -> {
                // The receiver must acknowledge retries without applying a write twice.
                if (s == 0) {
                    emit("+apply", 1)
                }
                if (s == 1) {
                    emit("+ack", 2)
                    if (bug) {
                        emit("apply duplicate", 3)
                    } else {
                        emit("resend ack", 1)
                    }
                }
            }
            "graph" -> {
                for (i in 0 until 3) {
                    if ((n and (1 shl (3 * s + i))) != 0) {
                        emit(if (i == 2) "+goal" else "move", i)
                    }
                }
            }
            "stress" -> {
                // A bounded binary tree avoids deep recursion in the host.
                for (i in 0 until 2) {
                    if (2 * s + i + 1 < n) {
                        emit("branch", 2 * s + i + 1)
                    }
                }
            }
        }
        return row
    }

    fun run(backend: Backend, mode: Mode) {
        val model = Model(listOf(0), next = ::successors)
        val report =
            model.check(backend, mode) {
                invariant("safe", ::safe)
                if (lesson != "stress") {
                    val finish = eventually(atom("goal", ::goal))
                    val work = step("work") { _, action, _ -> action.startsWith("+") }
                    reachable("possible", ::goal)
                    ltl("live", finish)
                    ltl("weak", finish, weak(work))
                    ltl("strong", finish, strong(work))
                }
            }
        val graph = checkNotNull(report.complete) { "the exploration did not complete" }
        val line = StringBuilder("$n $mode ${graph.states} ${graph.edges} ${graph.depth}")
        for (result in report.results) {
            result.trace?.let { model.replay(it, mode) }
            line.append(" ${result.name}=${result.verdict}")
        }
        println(line)
    }
}

fun main(args: Array<String>) {
    val lesson = args.getOrElse(0) { "counter" }
    val backend = Backend.parse(args.getOrElse(1) { "both" })
    val n = args.getOrElse(2) { "0" }.toInt()
    if (lesson == "graph") {
        for (i in 0 until (if (n == 0) 512 else n)) {
            for (mode in Mode.values()) Experiment(lesson, i, false).run(backend, mode)
        }
    } else {
        Experiment(lesson, n, n == 1).run(backend, Mode.Terminal)
    }
}
