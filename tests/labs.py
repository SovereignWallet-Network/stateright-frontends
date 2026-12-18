"""End-to-end verification through the public API of each language."""

import argparse, os, subprocess, tempfile, json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from oracle import build, require, replay
from inspect_trace import validate

PROGRAMS = {
    "go": ["bin/lab"],
    "c": ["bin/lab-c"],
    "cpp": ["bin/lab-cpp"],
    "python": ["python3", "python/lab.py"],
    "javascript": ["node", "javascript/lab.js"],
    "java": [
        "java",
        "-cp",
        "bin" + os.pathsep + os.environ.get("GSON", "bin/gson.jar"),
        "Lab",
    ],
    "csharp": ["dotnet", "bin/csharp/bin/Lab/release/Lab.dll"],
    "swift": ["bin/swift/release/Lab"],
    "kotlin": [
        "java",
        "-cp",
        os.pathsep.join(
            ["bin/lab-kotlin.jar", "bin", os.environ.get("GSON", "bin/gson.jar")]
        ),
        "LabKt",
    ],
}
# closed graph size, then safety, possibility, unconditional, weak and strong progress.
LESSONS = {
    "counter": [(4, 4, 3, "VWVVV"), (5, 5, 4, "XWVVV")],
    "mutex": [(3, 4, 1, "VWXXX"), (4, 8, 2, "XWXXX")],
    "delivery": [(2, 3, 1, "VWXVV"), (3, 5, 1, "XWXXX")],
    "election": [(27, 62, 3, "VWVVV"), (64, 193, 6, "XWVVV")],
    "commit": [(72, 151, 7, "VWXVV"), (77, 158, 7, "XWXXX")],
    "consensus": [(160, 343, 8, "VWVVV"), (156, 339, 9, "XWVVV")],
    "framing": [(23, 44, 7, "VWXXX"), (37, 70, 8, "XWXXX")],
    "repair": [(3, 4, 2, "VWXVV"), (4, 5, 2, "XWXXX")],
}


def graphs(count):
    for mask in range(count):
        g = [
            [(j, int(j == 2)) for j in range(3) if (1 << (3 * i + j)) & mask]
            for i in range(3)
        ]
        d = {0: 0}
        order = [0]
        for s in order:
            for t, _ in g[s]:
                if t not in d:
                    d[t] = d[s] + 1
                    order.append(t)
        for mode in ["Terminal", "Tlc"]:
            live = []
            for fair in [[], [(2, False)], [(2, True)]]:
                req, rows, v = build(
                    dict(graph=g, initial=[0], mode=mode, fair=fair, p=3, q=4, neg=0)
                )
                live.append(v[2])
            edges = sum(len(g[i]) + int(mode == "Tlc" or not g[i]) for i in order)
            yield mask, mode, (len(d), edges, max(d.values()), [v[0], v[1], *live])


def verify(line, i, mode, expected):
    n, e, d, answers = expected
    if isinstance(answers, str):
        answers = [
            {"V": "Verified", "W": "Witness", "X": "Violated"}[v] for v in answers
        ]
    want = [str(i), mode, str(n), str(e), str(d)] + [
        k + "=" + v for k, v in zip("safe possible live weak strong".split(), answers)
    ]
    require(line.split() == want, (line, want))


def check_language(pair):
    lang, cmd = pair
    recordings = {}
    with tempfile.TemporaryDirectory() as folder:
        for lesson, versions in LESSONS.items():
            for flag, expected in enumerate(versions):
                file = Path(folder) / (lesson + str(flag) + ".json")
                args = [*cmd, lesson, "both", str(flag)]
                env = dict(os.environ, SR_RECORD=str(file))
                line = subprocess.check_output(args, env=env, text=True, timeout=30)
                verify(line, flag, "Terminal", expected)
                data = json.loads(file.read_text())
                validate(data)
                recordings[lesson, flag] = data
                if lesson == "commit" and flag:
                    env = dict(os.environ, SR_REPLAY=str(file), SR_CACHE_ROWS="1")
                    verify(
                        subprocess.check_output(args, env=env, text=True, timeout=30),
                        flag,
                        "Terminal",
                        expected,
                    )
        print(lang, "8 lessons and 8 injected faults passed", flush=True)
        if count:
            output = subprocess.check_output(
                [*cmd, "graph", "both", str(count)], text=True, timeout=600
            )
            for line, case in zip(output.splitlines(), expected_graphs, strict=True):
                verify(line, *case)
            print(lang, count * 10, "graph verdict pairs passed", flush=True)

    return lang, recordings


def observable_graph(data):
    # Formula IDs differ because host libraries share expression nodes differently.
    q = data["request"]["queries"]
    predicates = [q[0]["root"], q[1]["root"]]
    predicates += [data["request"]["nodes"][x["root"]]["left"] for x in q[2:]]
    classes = [x["fair"][0]["id"] for x in q[3:]]
    return [
        (
            [k in row["truth"] for k in predicates],
            [
                (a["name"], a["to"], [k in a["truth"] for k in classes])
                for a in row["actions"]
            ],
        )
        for row in data["rows"]
    ]


def compare_recordings(all_models):
    # Check the entire observed graph, including parallel edges and slot order.
    total = 0
    baseline = next(iter(all_models.values()))
    for variant, ref in baseline.items():
        graph = observable_graph(ref)
        for lang, cases in all_models.items():
            d = cases[variant]
            require(
                observable_graph(d) == graph, (variant, lang, "observation mismatch")
            )
            for other, targets in all_models.items():
                if lang == other:
                    continue
                target = targets[variant]
                for key in ("tl", "upstream"):
                    for q, x in zip(
                        target["request"]["queries"], d[key]["results"], strict=True
                    ):
                        if "trace" in x:
                            replay(target["request"], target["rows"], q, x)
                            total += 1
    print(
        len(baseline) * len(all_models),
        "matching graphs,",
        total,
        "cross-language trace validations passed",
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--graphs", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=3)
    args = ap.parse_args()
    count = args.graphs
    expected_graphs = list(graphs(count))
    with ThreadPoolExecutor(args.jobs) as pool:
        compare_recordings(dict(pool.map(check_language, PROGRAMS.items())))
