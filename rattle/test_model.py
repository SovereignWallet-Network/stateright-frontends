from unittest import TestCase
from unittest.mock import patch

from model import decode, machine


class ModelTests(TestCase):
    def test_states(self):
        self.assertEqual(decode("2\n@ 1 2\n@ 3 -4\n", True), [(1,2), (3,-4)])
        self.assertEqual(decode("2\na 1 2\na 1 3\n", False),
                         [("a", (1,2)), ("a", (1,3))])
        self.assertEqual(decode("0\n", False), [])

    def test_protocol_errors(self):
        for output in ["", "1\n", "1\na\n", "1\n@ 4", "1\na hi", "0\na 1",
                       "1\na 9223372036854775808", "1\na -9223372036854775809"]:
            with self.subTest(output=output), self.assertRaises(ValueError):
                decode(output, False)
        with self.assertRaises(ValueError):
            decode("0", True)

    @patch.dict("os.environ", {"RATTLE_WORKSPACE":""})
    def test_no_implicit_fallback(self):
        with self.assertRaisesRegex(RuntimeError, "RATTLE_WORKSPACE"):
            with machine(__file__):
                self.fail("compiler selection ignored")

    def test_independent_requests(self):
        def fake(source, binary, compiler):
            binary.write_text("""#!/bin/sh
case "$1" in
    start) printf '1\\n@ 0\\n' ;;
    step) printf '1\\nincrement %d\\n' "$(($2+$3))" ;;
esac
""")
            binary.chmod(0o700)
        with patch("model.compile_model", fake), machine("ignored", 4) as checker:
            self.assertEqual(checker.initial, ((0,),))
            self.assertEqual(checker.next((2,)), [("increment", (6,))])
            self.assertEqual(checker.next((2,)), [("increment", (6,))])
