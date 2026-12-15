from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from worker.parsers.parser import Parser


QFX_SAMPLE = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE
INTU.BID:3000
<OFX>
<SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS><DTSERVER>20261209120000<LANGUAGE>ENG</SONRS></SIGNONMSGSRSV1>
<BANKMSGSRSV1><STMTTRNRS><TRNUID>1<STATUS><CODE>0<SEVERITY>INFO</STATUS><STMTRS><CURDEF>USD<BANKACCTFROM><BANKID>123<ACCTID>987654<ACCTTYPE>CHECKING</BANKACCTFROM><BANKTRANLIST><DTSTART>20261208120000<DTEND>20261209120000<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261208120000<TRNAMT>-1.25<FITID>tx-1<NAME>Coffee</STMTTRN></BANKTRANLIST><LEDGERBAL><BALAMT>123.45<DTASOF>20261209120000</LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1>
</OFX>"""


class ParserTests(unittest.TestCase):
    def test_ofx_and_qfx_extensions_use_the_ofx_parser(self):
        with patch("worker.parsers.parser.OfxParser") as ofx_parser_class:
            parser = Parser()
            ofx_parser = parser.parsers["ofx"]
            ofx_parser.parse.return_value = ["parsed"]

            for filename in ("statement.ofx", "statement.QFX"):
                with self.subTest(filename=filename):
                    self.assertEqual(parser.parse(filename), ["parsed"])
                    ofx_parser.parse.assert_called_with(filename)

    def test_ofx_and_qfx_statements_parse_into_transactions(self):
        samples = {
            ".ofx": QFX_SAMPLE.replace("INTU.BID:3000\n", ""),
            ".qfx": QFX_SAMPLE,
        }
        for extension, sample in samples.items():
            with self.subTest(extension=extension):
                with TemporaryDirectory() as directory:
                    path = Path(directory) / f"statement{extension}"
                    path.write_text(sample, encoding="ascii")

                    transactions = Parser().parse(str(path))

                self.assertEqual(len(transactions), 1)
                self.assertEqual(transactions[0]["bank_id"], "123")
                self.assertEqual(transactions[0]["account_id"], "987654")
                self.assertEqual(transactions[0]["transaction_id"], "tx-1")
                self.assertEqual(transactions[0]["type"], "debit")
                self.assertEqual(str(transactions[0]["amount"]), "-1.25")
                self.assertEqual(transactions[0]["description"], "")
                self.assertEqual(transactions[0]["payee"], "Coffee")
                self.assertEqual(str(transactions[0]["account_balance"]), "123.45")
                self.assertEqual(
                    transactions[0]["balance_as_of"].date().isoformat(),
                    "2026-12-09",
                )

    def test_invalid_ofx_ledger_balance_does_not_block_transactions(self):
        sample = QFX_SAMPLE.replace(
            "<BALAMT>123.45",
            "<BALAMT>not-a-number",
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "statement.ofx"
            path.write_text(sample, encoding="ascii")

            transactions = Parser().parse(str(path))

        self.assertEqual(len(transactions), 1)
        self.assertNotIn("account_balance", transactions[0])


if __name__ == "__main__":
    unittest.main()
