import hashlib
import re
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

INDEX_HTML = Path(__file__).resolve().parents[1] / "index.html"


class StaticSiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        html = INDEX_HTML.read_text(encoding="utf-8")
        m_hash = re.search(r'PASSWORD_SHA3_512\s*=\s*"([0-9a-f]+)"', html)
        assert m_hash, "PASSWORD_SHA3_512 not found"
        cls.expected_hash = m_hash.group(1)

        m_sha = re.search(r"(const KECCAK_RC = [\s\S]*?function sha3_512Hex[\s\S]*?\n    \})", html)
        m_xlsx = re.search(r"(function escapeXml[\s\S]*?return buildZipBlob\([\s\S]*?\n    \})", html)
        m_sqlite = re.search(r"(function encodeVarint[\s\S]*?function buildSqliteBytes[\s\S]*?\n    \})", html)
        assert m_sha and m_xlsx and m_sqlite, "JS helpers missing from index.html"
        cls.js_bundle = f"{m_sha.group(1)}\n{m_xlsx.group(1)}\n{m_sqlite.group(1)}"

    def test_sha3_512_matches_python(self):
        sample = "sample-check-123"
        py_hash = hashlib.sha3_512(sample.encode("utf-8")).hexdigest()
        self.assertEqual(len(self.expected_hash), 128)

        out = subprocess.check_output(
            ["node", "-e", f"{self.js_bundle}\nconsole.log(sha3_512Hex({sample!r}));"],
            text=True,
        ).strip()
        self.assertEqual(out, py_hash)

    def test_xlsx_and_sqlite_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            xlsx_path = Path(tmp) / "out.xlsx"
            sqlite_path = Path(tmp) / "out.sqlite"
            script = (
                f"{self.js_bundle}\n"
                "const fs = require('fs');\n"
                "class Blob { constructor(parts) { this.buf = Buffer.concat(parts.map(p => Buffer.from(p))); } }\n"
                "const rows = [{grade: 4, class_num: 1, student_num: 5, coupons: 2}, {grade: 6, class_num: 3, student_num: 29, coupons: 15}];\n"
                f"fs.writeFileSync({str(xlsx_path)!r}, buildXlsxBlob(rows).buf);\n"
                f"fs.writeFileSync({str(sqlite_path)!r}, Buffer.from(buildSqliteBytes(rows)));\n"
            )
            subprocess.check_call(["node", "-e", script])

            with zipfile.ZipFile(xlsx_path, "r") as zf:
                root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
                ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                self.assertEqual([e.text for e in root.findall(".//s:t", ns)], ["학년", "반", "번호", "쿠폰수"])
                self.assertEqual([e.text for e in root.findall(".//s:v", ns)], ["4", "1", "5", "2", "6", "3", "29", "15"])

            con = sqlite3.connect(sqlite_path)
            try:
                self.assertEqual(con.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertEqual(
                    con.execute("SELECT id, grade, class_num, student_num, coupons FROM coupon_entries").fetchall(),
                    [(1, 4, 1, 5, 2), (2, 6, 3, 29, 15)],
                )
            finally:
                con.close()


if __name__ == "__main__":
    unittest.main()
