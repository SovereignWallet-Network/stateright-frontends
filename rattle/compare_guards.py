"""Check how the two compilers handle an otherwise valid transition with a broken contract."""
from pathlib import Path
from subprocess import CalledProcessError
from tempfile import TemporaryDirectory

from model import machine


def main():
    original = Path(__file__).with_name("mailbox.rt").read_text()
    contract = "requires { count < 3 }"
    if original.count(contract) != 1:
        raise AssertionError("mailbox contract changed")
    with TemporaryDirectory() as folder:
        source = Path(folder) / "mutant.rt"
        source.write_text(original.replace(contract, "requires { count < 0 }"))
        with machine(source, 0, compiler="unproved") as model:
            row = model.next(model.initial[0])
            if row != [("send", (1, 0, 1, 0, 1))]:
                raise AssertionError(row)
            print("unproved emitted", row)
        with machine(source, 0, compiler="guarded") as model:
            try:
                model.next(model.initial[0])
            except CalledProcessError as error:
                if "rattlec: requires failed" not in (error.stderr or ""):
                    raise
                print("guarded stopped at the violated precondition")
            else:
                raise AssertionError("invalid transition accepted")


if __name__ == "__main__":
    main()
