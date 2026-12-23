"""Build static, offline-capable documentation from the examples and their test oracle."""

import json, os, re, shutil, subprocess, sys, tempfile, textwrap
from html import escape, unescape
from pathlib import Path
from urllib.parse import urljoin
import markdown
from pygments.formatters import HtmlFormatter
from lessons import LANGUAGES, LESSONS

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sys.path.insert(0, str(root / "tests"))
from labs import LESSONS as EXPECT, verify
from inspect_trace import html, validate

repo = "https://github.com/ANRGUSC/stateright-frontends"
source = repo + "/blob/main/"
site = Path("site")
site.mkdir(exist_ok=True)
pages = {}
titles = {}
search = []
if list(EXPECT) != list(LESSONS):
    raise ValueError("Update the documentation to match lesson order")


def read(f):
    return Path(f).read_text(encoding="utf-8")


def write(f, s):
    (site / f).write_text(s, encoding="utf-8")


def md(text):
    return markdown.markdown(
        text,
        extensions=["fenced_code", "tables", "toc", "codehilite", "sane_lists"],
        extension_configs={"codehilite": {"guess_lang": False}},
    )


def code(lang, s):
    return md("```" + lang + "\n" + textwrap.dedent(s).strip() + "\n```")


def local(f):
    """Render package docs and rebase repository links relative to their originals."""
    text = read(f).split("\n", 1)[1]

    def resolve(m):
        href = m[1]
        if ":" in href or href.startswith("#"):
            return m[0]
        return "](" + urljoin(source + str(f), href) + ")"

    return md(re.sub(r"\]\(([^)]+)\)", resolve, text))


def link(slug, title, attr=""):
    return f'<a href="{slug}.html" {attr}>{escape(title)}</a>'


def tabs(lang, suffix=""):
    return (
        '<nav class="switch" aria-label="Switch language">'
        + "".join(
            link(l + suffix, v[0], 'aria-current="page"' if l == lang else "")
            for l, v in LANGUAGES.items()
        )
        + (
            link("rattle", "Rattle", 'aria-current="page"' if lang == "rattle" else "")
            if not suffix
            else ""
        )
        + "</nav>"
    )


def toc(lang):
    return (
        '<ol class="lessons">'
        + "".join(
            f'<li>{link(lang+"-"+k,v[0])}<small>{escape(v[1])}</small></li>'
            for k, v in LESSONS.items()
        )
        + "</ol>"
    )


def add(slug, title, body, section="Guide", lang=None):
    pages[slug] = (title, body, section, lang)
    titles[slug] = title
    content = " ".join(
        unescape(
            re.sub(r"<[^>]+>", " ", re.sub("<pre>.*?</pre>", " ", body, flags=re.S))
        ).split()
    )
    search.append(
        [
            title + (" · " + LANGUAGES[lang][0] if lang else ""),
            slug + ".html",
            content[:5500],
        ]
    )


def parts(lang, k, s, begin, end):
    idx = list(LESSONS).index(k)
    if lang == "python":
        tag = r'^(?: +)(?:el)?if lesson == "(\w+)":'
    elif lang == "kotlin":
        tag = r'^\s*"(\w+)" ->'
    else:
        tag = r'^\s*case "?(\w+)"?:'
    matches = list(re.finditer(tag, s, re.M))
    blocks = [
        s[m.start() : n.start()]
        for m, n in zip(matches, matches[1:])
        if m[1] in (str(idx), k)
    ]
    if len(blocks) != 3:
        raise ValueError((lang, k, len(blocks)))
    start = s.rfind("\n", 0, s.index(begin)) + 1
    batch = s[start : s.index(end, start)].rstrip()
    if batch.endswith("\n}"):
        batch = batch[:-1]
    if lang == "java":
        batch = batch.removesuffix("\n  }")
    return [code(lang, snippet) for snippet in blocks + [batch]]


def trace(k, bug):
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "run.json"
        line = subprocess.check_output(
            [sys.executable, "python/lab.py", k, "both", str(bug)],
            text=True,
            timeout=30,
            env=dict(os.environ, SR_RECORD=str(f)),
        )
        verify(line, bug, "Terminal", EXPECT[k][bug])
        data = json.loads(read(f))
        validate(data)
        return data


def results(k):
    out = "| Variant | States | Edges | Depth | Safe | Possible | Live | Weak | Strong |\n|---|---:|---:|---:|---|---|---|---|---|\n"
    for name, (n, e, d, answers) in zip(["Intact", "Fault"], EXPECT[k]):
        vs = " | ".join(
            dict(V="Verified", W="Witness", X="Violated")[a] for a in answers
        )
        out += f"| {name} | {n} | {e} | {d} | {vs} |\n"
    return md(out)


def examples():
    for k in LESSONS:
        data = trace(k, 1)
        write("trace-" + k + ".html", html(data))
        if k == "commit":
            write("explorer.html", html(data))
        hops = data["tl"]["results"][0]["trace"]["prefix"]
        sequence = " → ".join(x["action"] for x in hops)
        for lang, (name, file, prepare, cmd, begin, end) in LANGUAGES.items():
            n = list(LESSONS).index(k) + 1
            title, goal, explanation, fault, exercise = LESSONS[k]
            safe, progress, actions, queries = parts(lang, k, read(file), begin, end)
            commands = "\n".join(
                line
                for line in (prepare, f"{cmd} {k} both 0", f"{cmd} {k} both 1")
                if line
            )
            body = tabs(lang, "-" + k) + f'<p class="lead">{escape(goal)}</p>'
            body += md(
                f"Run from the repository root after [setting up {name}]({lang}.html). The final argument selects the intact model (`0`) or a deliberate fault (`1`). Replace `both` with `stateright-tl` or `stateright` to select one engine."
            )
            body += code("sh", commands)
            body += md(
                "## Read the results\n\nThe first three counts describe the completed graph. Depth is the longest shortest path from a start state. All examples here use Terminal completion."
            )
            body += results(k)
            body += md(
                "**Safe** checks every reachable state. **Possible** asks for one path to the goal. **Live** asks whether every execution reaches the goal. **Weak** and **Strong** repeat the last question with fairness on the group of real actions whose names start with `+`."
            )
            body += md("## Model the choices\n\n" + explanation)
            body += (
                actions
                + md("### Safety predicate")
                + safe
                + md("### Progress goal")
                + progress
            )
            body += (
                "<details><summary>Build the property batch and replay traces</summary>"
                + queries
                + "</details>"
            )
            body += f'<p><a href="{source+file}">Full {escape(name)} source →</a></p>'
            body += md("## Inspect the failure\n\n" + fault)
            body += (
                f'<div class="callout"><small>ONE VIOLATING PREFIX</small><p>{escape(sequence)}</p>'
                + link("trace-" + k, "Step through this trace →")
                + "</div>"
            )
            body += md("## Try a change\n\n" + exercise)
            if n < 8:
                key = list(LESSONS)[n]
                body += (
                    '<p class="next">'
                    + link(lang + "-" + key, "Next · " + LESSONS[key][0] + " →")
                    + "</p>"
                )
            else:
                body += (
                    '<p class="next">'
                    + link("raft", "Case study · Upgrade a Raft cluster →")
                    + "</p>"
                )
            add(lang + "-" + k, title, body, f"Lesson {n:02} / 08 · {name}", lang)


def language_pages():
    for lang, (name, *_) in LANGUAGES.items():
        body = tabs(lang) + md(
            "Start with [the engine setup](install.html), then use the library in a project of your own. All commands on this page assume the repository root unless stated otherwise."
        )
        body += "<h2>Eight experiments</h2>" + toc(lang)
        body += "<h2>Installation and API</h2>" + local(lang + "/README.md")
        if lang == "javascript":
            body += md(
                "## TypeScript with immutable state\n\nThe shared runtime ships type declarations. Compile this example using the strict command above."
            ) + code("ts", read("javascript/retry.ts"))
        add(lang, name, body, "Language guide", lang)


def rattle_page():
    body = tabs("rattle")
    body += md(
        "The Rattle worker adapter uses the same checkers and Python property "
        "API as the other frontends. It is an experimental source-checkout "
        "integration with its own examples and conformance tests."
    )
    body += md("[Case study · How a fully written HTTP response disappeared in a Rattle implementation](rattle/case-studies/rattle-http1/index.html)")
    body += local("rattle/README.md")
    body += md("## Inspect the channel transition function")
    body += code("rust", read("rattle/channel.rt"))
    body += md(
        "The executable provides one initial state or a list of possible "
        "successors. The Python harness defines properties and replays the "
        "checker reports. Review the "
        f"[driver]({source}rattle/channel.py) and "
        f"[mailbox replay]({source}rattle/mailbox.py)."
    )
    add("rattle", "Rattle frontend", body, "Experimental language guide")


CASE_STUDIES = [
    ("raft.html", "Mixed-version Raft",
     "Model a rolling upgrade across two versions of etcd Raft."),
    ("rattle/case-studies/rattle-http1/index.html", "Rattle HTTP/1.1",
     "Study end-to-end response delivery across locally verified engines."),
    ("rattle-raft.html", "Rattle Raft",
     "Use a finite model to study distributed safety and progress."),
    ("kafka-envoy.html", "Kafka and Envoy",
     "Explore producer recovery and the role of the networking environment."),
    ("react.html", "React stale response",
     "Check an asynchronous interface and its response-ordering guarantee."),
]


def home():
    study_cards = "".join(
        f'<a href="{href}"><strong>{escape(title)}</strong>'
        f'<small>{escape(description)} <span>→</span></small></a>'
        for href, title, description in CASE_STUDIES
    )
    cards = "".join(
        f'<a href="{k}.html"><strong>{v[0]}</strong><small>{req} <span>→</span></small></a>'
        for (k, v), req in zip(
            LANGUAGES.items(),
            [
                "Python 3.10+",
                "Go 1.23+",
                "C11 · json-c",
                "C++17 · json-c",
                "JDK 17+",
                "Node.js · ESM",
                ".NET SDK 8+",
                "Swift 5.9+",
                "JDK 17+ · kotlinc",
            ],
        )
    )
    cards += '<a href="rattle.html"><strong>Rattle</strong><small>Experimental · native worker <span>→</span></small></a>'
    return f"""<section class="hero"><div><small>ANRG USC &nbsp; / &nbsp; MODEL CHECKING</small>
    <h1>Can a packet get<br>lost forever?</h1>
    <p>Write a protocol in your language. Explore every choice in a finite model, compare two checkers and replay the execution that breaks a guarantee.</p>
    <div class="actions">{link("install","Get started →",'class="primary"')}{link("trace-delivery","Explore a trace")}<a href="#case-studies">Case studies</a></div></div>
    <div class="figure">{read("docs/link.svg")}<small>EXAMPLE 03 &nbsp; / &nbsp; LOSSY DELIVERY</small>
    <div>Eventually delivered <b class="bad">Violated</b></div>
    <div>With fair delivery <b>Verified</b></div></div></section>
    <h2 id="case-studies">Case studies</h2><p>Explore how model checking complements implementation testing in real-world systems.</p>
    <section class="cards" aria-labelledby="case-studies">{study_cards}</section>
    <h2>Choose your language</h2><p>Follow eight runnable experiments in the nine general-purpose clients, or try the Rattle channel and mailbox examples.</p>
    <section class="cards">{cards}</section>
    <h2>Where to go next</h2><section class="further">
    <div>{link("guide","Design a finite model")}<p>Choose the right state, expose failure scenarios and decide when fairness is justified.</p></div>
    <div>{link("raft","Upgrade a Raft cluster")}<p>Watch two versions of etcd Raft exchange messages and find a rollout that blocks a write.</p></div>
    <div>{link("testing","Test the checkers")}<p>Compare the engines against an independent graph oracle, TLC and injected faults.</p></div></section>"""


nav = [
    ("Learn", ["install", "guide", "backends", "replay"]),
    ("Case studies", None),
    ("Languages", [*LANGUAGES, "rattle"]),
    ("Faults and contracts", ["discovery", "faults", "histories", "raftfaults", "prepare-vote"]),
    ("Reference", ["testing", "performance", "wire", "troubleshooting"]),
]


def render():
    for slug, (title, body, section, lang) in pages.items():
        items = ""
        for category, keys in nav:
            items += f"<h4>{category}</h4>"
            if keys is None:
                for href, label, _ in CASE_STUDIES:
                    current = ' aria-current="page"' if href == slug + ".html" else ""
                    items += f'<a href="{href}"{current}>{escape(label)}</a>'
                continue
            for key in keys:
                items += link(
                    key, titles[key], 'aria-current="page"' if slug == key else ""
                )
                if key == lang:
                    items += (
                        '<div class="sub">'
                        + "".join(
                            link(
                                lang + "-" + k,
                                v[0],
                                'aria-current="page"' if slug == lang + "-" + k else "",
                            )
                            for k, v in LESSONS.items()
                        )
                        + "</div>"
                    )
        content = (
            body
            if slug == "index"
            else f"<small>{escape(section.upper())}</small><h1>{escape(title)}</h1>"
            + body
        )
        article = content.replace("<table>", '<div class="scroll"><table>').replace(
            "</table>", "</table></div>"
        )
        write(
            slug + ".html",
            f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
        <title>{escape(title)}{" · "+LANGUAGES[lang][0] if lang else ""} | Stateright Frontends</title>
        <link rel="stylesheet" href="style.css"><script src="search.js" defer></script><script src="ui.js" defer></script></head>
        <body><header><div><button aria-controls="menu" aria-expanded="false" id="toggle" aria-label="Toggle menu">☰</button>
        <a class="brand" href="index.html"><i>↻</i> Stateright <span>Frontends</span></a>
        <div id="search"><input id="q" type="search" placeholder="Search guides and examples" aria-label="Search documentation" autocomplete="off"><div id="hits" hidden></div></div>
        <a class="git" href="{repo}">GitHub →</a></div></header>
        <div class="layout"><aside id="menu">{items}</aside><main>{article}<footer>Stateright Frontends &nbsp; / &nbsp; ANRG USC &nbsp; · &nbsp; <a href="LICENSE.txt">BSD-3-Clause</a> &nbsp; · &nbsp; <a href="{repo}/issues">Report an issue</a></footer></main></div></body></html>""",
        )
    write(
        "style.css",
        read("docs/style.css")
        + "\n"
        + HtmlFormatter(style="friendly").get_style_defs(".codehilite"),
    )
    story = site / "rattle/case-studies/rattle-http1"
    story.mkdir(parents=True, exist_ok=True)
    shutil.copy2("docs/rattle-http1.html", story / "index.html")
    shutil.copy2("docs/ui.js", site)
    shutil.copy2("LICENSE", site / "LICENSE.txt")
    write("search.js", "const entries = " + json.dumps(search))
    for path in site.glob("*.html"):
        for ref in re.findall(r'(?:href|src)="([^"]+)"', read(path)):
            if (
                not ref.startswith(("#", "https:", "http:"))
                and not (site / ref.split("#")[0]).is_file()
            ):
                raise RuntimeError((path, ref))
    print(
        f"Built {len(pages)} searchable pages and 8 example viewers. Internal targets exist."
    )


if __name__ == "__main__":
    add("index", "Home", home())
    for slug, title in [
        ("install", "Installation"),
        ("guide", "Modeling a protocol"),
        ("replay", "Replay a failure"),
        ("troubleshooting", "Troubleshooting"),
    ]:
        add(slug, title, md(read("docs/" + slug + ".md").split("\n", 1)[1]))
    readme = read("README.md")
    add(
        "backends",
        "Switch checkers",
        md(
            readme.split("## Select a backend")[1]
            .split("## Design the harness")[0]
            .replace("engine-upstream/README.md", source + "engine-upstream/README.md")
        ),
    )
    for slug, title, file in [
        ("raft", "Raft rolling upgrade", "go/examples/raft/README.md"),
        ("react", "React stale response", "examples/react/README.md"),
        ("rattle-raft", "Evaluating a Rattle Raft implementation", "docs/rattle-raft.md"),
        ("kafka-envoy", "Kafka and Envoy: when correct components fail to recover together", "docs/kafka-envoy.md"),
        ("discovery", "Choosing properties", "docs/discovery.md"),
        ("asyncio", "Real asyncio code", "docs/asyncio.md"),
        ("faults", "Fault campaigns", "docs/faults.md"),
        ("histories", "Client histories", "docs/histories.md"),
        ("raftfaults", "Raft partitions", "go/examples/raftfaults/README.md"),
        ("prepare-vote", "Prepare and vote", "examples/prepare-vote/README.md"),
        ("testing", "Validation and CI", "tests/README.md"),
        ("performance", "Time and memory", "benchmarks/README.md"),
        ("wire", "Wire protocol", "PROTOCOL.md"),
    ]:
        add(
            slug, title, local(file),
            "Case study" if slug in ("raft", "react", "rattle-raft", "kafka-envoy") else "Reference",
        )
    language_pages()
    rattle_page()
    examples()
    render()
