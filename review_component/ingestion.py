"""Real document ingestion and normalization for uploaded PDF, DOCX, and TXT/MD files.

Zero external third-party dependencies (pure Python stdlib + zlib).
Preserves exact page markers (`=== Page N ===` and `=== Page N: NOT READ (...) ===`) matching
`FORMAT.md` and `trial_kit/validate.py`, and reports scanned/image/unsupported formats honestly
without inventing text or hiding OCR gaps.
"""
from __future__ import annotations

import base64
import hashlib
import math
import os
import re
import zipfile
import zlib
import xml.etree.ElementTree as ET
from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

SUPPORTED_UPLOAD_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB per uploaded file

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_W_NS}}}"
_OCR_REASON = (
    "Scanned/image page contains no selectable text and no local OCR engine "
    "(e.g., Tesseract/Poppler) is configured in this environment."
)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── Plain text / Markdown ingestion ──────────────────────────────────────────


def _decode_plain_text(data: bytes, filename: str) -> Tuple[Optional[str], List[str], Optional[str]]:
    """Decode text/markdown bytes safely; reject binary payloads with NUL bytes."""
    if not data:
        return None, [], f"Uploaded text file {filename!r} is empty (0 bytes)."
    if b"\x00" in data[:4096]:
        # UTF-16 BOM contains NUL bytes legitimately; allow BOM UTF-16 only.
        if not (data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff")):
            return (
                None,
                [],
                f"File {filename!r} appears to contain binary data rather than plain UTF-8/UTF-16 text.",
            )

    warnings: List[str] = []
    for enc in ("utf-8-sig", "utf-8", "utf-16"):
        try:
            txt = data.decode(enc)
            if txt.strip():
                return txt.replace("\r\n", "\n").replace("\r", "\n"), warnings, None
            return None, warnings, f"Uploaded file {filename!r} contains only whitespace."
        except UnicodeDecodeError:
            continue

    txt = data.decode("cp1252", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    warnings.append(f"Decoded {filename!r} using CP1252 fallback (non-UTF-8 characters replaced if invalid).")
    if not txt.strip():
        return None, warnings, f"Uploaded file {filename!r} has no readable text."
    return txt, warnings, None


# ── DOCX (OOXML) ingestion ──────────────────────────────────────────────────


def _extract_xml_paragraphs(xml_bytes: bytes) -> List[str]:
    root = ET.fromstring(xml_bytes)
    lines: List[str] = []

    def _p_text(p_el: ET.Element) -> str:
        parts: List[str] = []
        for el in p_el.iter():
            tag = el.tag
            if tag == f"{_W}t" and el.text:
                parts.append(el.text)
            elif tag == f"{_W}delText":
                continue
            elif tag == f"{_W}tab":
                parts.append("\t")
            elif tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
        return "".join(parts).strip()

    body = root.find(f"{_W}body")
    container = body if body is not None else root
    for child in list(container):
        if child.tag == f"{_W}p":
            txt = _p_text(child)
            if txt:
                lines.append(txt)
        elif child.tag == f"{_W}tbl":
            for tr in child.findall(f".//{_W}tr"):
                row_cells: List[str] = []
                for tc in tr.findall(f"{_W}tc"):
                    cell_paras = [_p_text(p) for p in tc.findall(f".//{_W}p")]
                    cell_txt = " ".join(c for c in cell_paras if c).strip()
                    if cell_txt:
                        row_cells.append(cell_txt)
                if row_cells:
                    lines.append(" | ".join(row_cells))
    return lines


def _ingest_docx(data: bytes, filename: str) -> Tuple[Optional[str], List[str], Optional[str]]:
    """Parse OOXML .docx archive into paragraphs and flattened tables using stdlib zipfile."""
    import io

    warnings: List[str] = []
    if not data:
        return None, warnings, f"Uploaded DOCX file {filename!r} is empty (0 bytes)."
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return (
            None,
            warnings,
            f"Malformed DOCX file {filename!r}: archive is corrupted or uses unsupported legacy binary format.",
        )

    with zf:
        names = set(zf.namelist())
        if "EncryptedPackage" in names or "EncryptionInfo" in names:
            return None, warnings, f"DOCX file {filename!r} is encrypted/password-protected and cannot be read."
        if "word/document.xml" not in names:
            return (
                None,
                warnings,
                f"Invalid DOCX structure in {filename!r}: missing required 'word/document.xml' part.",
            )

        all_lines: List[str] = []
        ordered_parts = ["word/document.xml"]
        ordered_parts.extend(sorted(n for n in names if re.fullmatch(r"word/header\d*\.xml", n)))
        ordered_parts.extend(sorted(n for n in names if re.fullmatch(r"word/footer\d*\.xml", n)))
        if "word/footnotes.xml" in names:
            ordered_parts.append("word/footnotes.xml")

        for part in ordered_parts:
            try:
                raw_xml = zf.read(part)
                part_lines = _extract_xml_paragraphs(raw_xml)
                if part == "word/document.xml":
                    all_lines.extend(part_lines)
                elif part_lines:
                    label = os.path.basename(part).replace(".xml", "").title()
                    all_lines.extend(part_lines)
                    warnings.append(f"Included supplementary DOCX XML part ({label}).")
            except ET.ParseError as exc:
                if part == "word/document.xml":
                    return None, warnings, f"Malformed XML in {filename!r} ({part}): {exc}"
                warnings.append(f"Skipped malformed optional part {part} in {filename!r}: {exc}")

    text = "\n".join(all_lines).strip()
    if not text:
        return None, warnings, f"DOCX file {filename!r} contains no extractable paragraph or table text."
    return text, warnings, None


# ── Pure-Python Digital PDF Parser (zlib + ToUnicode + scan detection) ────────


class _PdfName(str):
    pass


class _PdfRef:
    __slots__ = ("obj_num", "gen_num")

    def __init__(self, obj_num: int, gen_num: int) -> None:
        self.obj_num = obj_num
        self.gen_num = gen_num


class _PdfStream:
    __slots__ = ("header", "data")

    def __init__(self, header: Dict[str, Any], data: bytes) -> None:
        self.header = header
        self.data = data


_WS_BYTES = b" \t\r\n\x00\x0c"
_DELIM_BYTES = b"()<>[]{}/%"


def _decode_pdf_name(raw: bytes) -> _PdfName:
    out = bytearray()
    i = 0
    while i < len(raw):
        if raw[i] == 35 and i + 2 < len(raw):  # '#' hex escape
            try:
                out.append(int(raw[i + 1 : i + 3].decode("ascii"), 16))
                i += 3
                continue
            except Exception:
                pass
        out.append(raw[i])
        i += 1
    return _PdfName("/" + out.decode("latin-1"))


def _read_pdf_obj(buf: bytes, pos: int) -> Tuple[Any, int]:
    n = len(buf)

    def _skip_ws_comments(p: int) -> int:
        while p < n:
            if buf[p] in _WS_BYTES:
                p += 1
            elif buf[p] == 37:  # '%' comment
                while p < n and buf[p] not in (10, 13):
                    p += 1
            else:
                break
        return p

    pos = _skip_ws_comments(pos)
    if pos >= n:
        return None, pos

    ch = buf[pos]

    # Literal string (...)
    if ch == 40:  # '('
        pos += 1
        depth = 1
        out = bytearray()
        while pos < n and depth > 0:
            b = buf[pos]
            if b == 92:  # '\\'
                pos += 1
                if pos >= n:
                    break
                esc = buf[pos]
                if esc in (10, 13):
                    if esc == 13 and pos + 1 < n and buf[pos + 1] == 10:
                        pos += 1
                elif esc == 110:  # n
                    out.append(10)
                elif esc == 114:  # r
                    out.append(13)
                elif esc == 116:  # t
                    out.append(9)
                elif esc == 98:  # b
                    out.append(8)
                elif esc == 102:  # f
                    out.append(12)
                elif 48 <= esc <= 55:
                    oct_digits = bytes([esc])
                    for _ in range(2):
                        if pos + 1 < n and 48 <= buf[pos + 1] <= 55:
                            pos += 1
                            oct_digits += bytes([buf[pos]])
                        else:
                            break
                    out.append(int(oct_digits, 8) & 0xFF)
                else:
                    out.append(esc)
                pos += 1
            elif b == 40:
                depth += 1
                out.append(b)
                pos += 1
            elif b == 41:
                depth -= 1
                if depth > 0:
                    out.append(b)
                pos += 1
            else:
                out.append(b)
                pos += 1
        return bytes(out), pos

    # Dictionary << ... >> or hex string < ... >
    if ch == 60:  # '<'
        if pos + 1 < n and buf[pos + 1] == 60:
            pos += 2
            d: Dict[str, Any] = {}
            while pos < n:
                pos = _skip_ws_comments(pos)
                if pos + 1 < n and buf[pos : pos + 2] == b">>":
                    pos += 2
                    break
                k, pos = _read_pdf_obj(buf, pos)
                if k is None:
                    break
                v, pos = _read_pdf_obj(buf, pos)
                d[str(k)] = v
            pos_after = _skip_ws_comments(pos)
            if buf[pos_after : pos_after + 6] == b"stream":
                s_pos = pos_after + 6
                if buf[s_pos : s_pos + 2] == b"\r\n":
                    s_pos += 2
                elif s_pos < n and buf[s_pos] in (10, 13):
                    s_pos += 1
                raw_len = d.get("/Length")
                used_exact_len = False
                if isinstance(raw_len, int) and raw_len >= 0 and s_pos + raw_len <= n:
                    after_len = _skip_ws_comments(s_pos + raw_len)
                    if buf[after_len : after_len + 9] == b"endstream":
                        raw_stream = buf[s_pos : s_pos + raw_len]
                        next_pos = after_len + 9
                        used_exact_len = True
                if not used_exact_len:
                    end_idx = buf.find(b"endstream", s_pos)
                    if end_idx == -1:
                        end_idx = n
                    raw_stream = buf[s_pos:end_idx]
                    # Do NOT strip trailing \r/\n blindly when FlateDecode stream could end in 0x0a/0x0d.
                    if d.get("/Filter") != _PdfName("/FlateDecode"):
                        if raw_stream.endswith(b"\r\n"):
                            raw_stream = raw_stream[:-2]
                        elif raw_stream.endswith(b"\n") or raw_stream.endswith(b"\r"):
                            raw_stream = raw_stream[:-1]
                    next_pos = end_idx + 9 if end_idx < n else n
                return _PdfStream(d, raw_stream), next_pos
            return d, pos
        # Hex string <...>
        pos += 1
        hex_chars = bytearray()
        while pos < n and buf[pos] != 62:  # '>'
            b = buf[pos]
            if b not in _WS_BYTES:
                hex_chars.append(b)
            pos += 1
        if pos < n and buf[pos] == 62:
            pos += 1
        if len(hex_chars) % 2 == 1:
            hex_chars.append(48)  # pad trailing '0' per PDF spec
        try:
            return bytes.fromhex(hex_chars.decode("ascii")), pos
        except Exception:
            return b"", pos

    # Array [...]
    if ch == 91:  # '['
        pos += 1
        arr: List[Any] = []
        while pos < n:
            pos = _skip_ws_comments(pos)
            if pos >= n or buf[pos] == 93:  # ']'
                if pos < n:
                    pos += 1
                break
            val, pos = _read_pdf_obj(buf, pos)
            arr.append(val)
        return arr, pos

    # Name /...
    if ch == 47:  # '/'
        pos += 1
        start = pos
        while pos < n and buf[pos] not in _WS_BYTES and buf[pos] not in _DELIM_BYTES:
            pos += 1
        return _decode_pdf_name(buf[start:pos]), pos

    # Token (number, R ref, boolean, null, keyword)
    start = pos
    while pos < n and buf[pos] not in _WS_BYTES and buf[pos] not in _DELIM_BYTES:
        pos += 1
    tok = buf[start:pos].decode("latin-1")
    if tok == "true":
        return True, pos
    if tok == "false":
        return False, pos
    if tok == "null":
        return None, pos
    if re.fullmatch(r"[+-]?\d+", tok):
        i_val = int(tok)
        save_pos = pos
        p2 = _skip_ws_comments(pos)
        if p2 < n and 48 <= buf[p2] <= 57:
            t2_start = p2
            while p2 < n and buf[p2] not in _WS_BYTES and buf[p2] not in _DELIM_BYTES:
                p2 += 1
            t2 = buf[t2_start:p2].decode("latin-1")
            p3 = _skip_ws_comments(p2)
            if re.fullmatch(r"\d+", t2) and p3 < n and buf[p3 : p3 + 1] == b"R":
                p3_after = p3 + 1
                if p3_after >= n or buf[p3_after] in _WS_BYTES or buf[p3_after] in _DELIM_BYTES:
                    return _PdfRef(i_val, int(t2)), p3_after
        return i_val, save_pos
    if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+)", tok):
        return float(tok), pos
    return tok, pos


def _decode_pdf_stream(stream: _PdfStream) -> Tuple[Optional[bytes], Optional[str]]:
    filters_raw = stream.header.get("/Filter")
    if filters_raw is None:
        return stream.data, None
    filters = filters_raw if isinstance(filters_raw, list) else [filters_raw]
    data = stream.data
    for f in filters:
        fname = str(f)
        if fname == "/FlateDecode":
            try:
                data = zlib.decompress(data)
            except zlib.error as zerr:
                decompressed = None
                try:
                    decompressed = zlib.decompressobj().decompress(data)
                except zlib.error:
                    try:
                        decompressed = zlib.decompress(data, -zlib.MAX_WBITS)
                    except zlib.error:
                        pass
                if decompressed is None:
                    return None, f"FlateDecode decompression error: {zerr}"
                data = decompressed
            dp = stream.header.get("/DecodeParms")
            if isinstance(dp, dict) and int(dp.get("/Predictor") or 1) >= 10:
                cols = int(dp.get("/Columns") or 1)
                row_len = cols + 1
                if row_len > 1 and len(data) % row_len == 0:
                    prev = bytearray(cols)
                    unfiltered = bytearray()
                    for off in range(0, len(data), row_len):
                        ptype = data[off]
                        row = bytearray(data[off + 1 : off + row_len])
                        if ptype == 2:  # PNG Up predictor (common in PDF XRef streams)
                            for c_idx in range(cols):
                                row[c_idx] = (row[c_idx] + prev[c_idx]) & 0xFF
                        elif ptype == 1:  # PNG Sub
                            for c_idx in range(1, cols):
                                row[c_idx] = (row[c_idx] + row[c_idx - 1]) & 0xFF
                        unfiltered.extend(row)
                        prev = row
                    data = bytes(unfiltered)
        elif fname == "/ASCIIHexDecode":
            clean = re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">", 1)[0])
            if len(clean) % 2:
                clean += b"0"
            data = bytes.fromhex(clean.decode("ascii"))
        elif fname == "/ASCII85Decode":
            cleaned = data.split(b"~>", 1)[0]
            data = base64.a85decode(cleaned, foldspaces=True)
        else:
            return None, f"Unsupported PDF stream filter {fname}"
    return data, None


def _parse_tounicode_cmap(cmap_bytes: bytes) -> Dict[bytes, str]:
    text = cmap_bytes.decode("latin-1", errors="replace")
    mapping: Dict[bytes, str] = {}

    def _hex_to_str(h_hex: str) -> str:
        raw = bytes.fromhex(h_hex)
        if len(raw) % 2 == 0 and len(raw) >= 2:
            try:
                return raw.decode("utf-16-be")
            except UnicodeDecodeError:
                pass
        return raw.decode("latin-1", errors="replace")

    for sec in re.finditer(r"beginbfchar(.*?)endbfchar", text, re.S):
        for pair in re.finditer(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", sec.group(1)):
            mapping[bytes.fromhex(pair.group(1))] = _hex_to_str(pair.group(2))

    for sec in re.finditer(r"beginbfrange(.*?)endbfrange", text, re.S):
        body = sec.group(1)
        pos = 0
        while pos < len(body):
            m = re.search(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*", body[pos:])
            if not m:
                break
            pos += m.end()
            lo = int(m.group(1), 16)
            hi = int(m.group(2), 16)
            key_len = max(1, len(m.group(1)) // 2)
            if pos < len(body) and body[pos] == "[":
                end_b = body.find("]", pos)
                if end_b == -1:
                    break
                items = re.findall(r"<([0-9A-Fa-f]+)>", body[pos:end_b])
                for idx, h in enumerate(items):
                    if lo + idx <= hi:
                        mapping[(lo + idx).to_bytes(key_len, "big")] = _hex_to_str(h)
                pos = end_b + 1
            else:
                m_dst = re.match(r"<([0-9A-Fa-f]+)>", body[pos:])
                if m_dst:
                    dst_int = int(m_dst.group(1), 16)
                    dst_len = max(2, len(m_dst.group(1)) // 2)
                    for idx in range(0, min(512, (hi - lo) + 1)):
                        val_bytes = (dst_int + idx).to_bytes(dst_len, "big")
                        mapping[(lo + idx).to_bytes(key_len, "big")] = val_bytes.decode("utf-16-be", errors="replace")
                    pos += m_dst.end()
    return mapping


class _PdfDoc:
    """Pure-Python PDF container parser respecting incremental /Prev xref revision chains."""

    def __init__(self, buf: bytes) -> None:
        self.buf = buf
        self.objects: Dict[int, Any] = {}
        self.objstm_entries: Dict[int, Tuple[int, int]] = {}
        self.trailer: Dict[str, Any] = {}
        self.warnings: List[str] = []
        self.revisions_count: int = 0
        self._load()

    def _read_indirect_at(self, offset: int, expected_onum: Optional[int] = None) -> Tuple[Optional[int], Any, bool]:
        """Parse `N G obj <val> endobj` starting near `offset`. Returns (obj_num, value, is_complete)."""
        n = len(self.buf)
        if offset < 0 or offset >= n:
            return None, None, False
        window = self.buf[offset : min(n, offset + 96)]
        m = re.match(rb"[\s\x00]*(\d+)\s+(\d+)\s+obj\b", window)
        if not m:
            return None, None, False
        onum = int(m.group(1))
        if expected_onum is not None and onum != expected_onum:
            return None, None, False
        val_pos = offset + m.end()
        val, next_pos = _read_pdf_obj(self.buf, val_pos)
        tail_slice = self.buf[next_pos : min(n, next_pos + 128)]
        if isinstance(val, _PdfStream):
            is_complete = bool(re.match(rb"\s*endobj\b", tail_slice))
        else:
            is_complete = b"endobj" in self.buf[val_pos : min(n, next_pos + 64)]
        return onum, val, is_complete

    def _parse_classic_xref(self, offset: int) -> Optional[Dict[str, Any]]:
        """Parse a classic `xref ... trailer <<...>>` section at `offset`."""
        n = len(self.buf)
        if offset < 0 or offset >= n:
            return None
        pos = offset
        while pos < n and self.buf[pos] in _WS_BYTES:
            pos += 1
        if self.buf[pos : pos + 4] != b"xref":
            return None
        pos += 4
        entries: Dict[int, Tuple[str, int, int]] = {}
        while pos < n:
            while pos < n and self.buf[pos] in _WS_BYTES:
                pos += 1
            if self.buf[pos : pos + 7] == b"trailer":
                break
            line_end = self.buf.find(b"\n", pos)
            if line_end == -1:
                line_end = self.buf.find(b"\r", pos)
            if line_end == -1:
                return None
            hdr_line = self.buf[pos:line_end].decode("latin-1", errors="replace").strip()
            parts = hdr_line.split()
            if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
                return None
            start_obj = int(parts[0])
            count = int(parts[1])
            pos = line_end + 1
            for i in range(count):
                rec_m = re.match(rb"\s*(\d{10})\s+(\d{5})\s+([nf])", self.buf[pos : pos + 32])
                if not rec_m:
                    return None
                byte_off = int(rec_m.group(1))
                gen = int(rec_m.group(2))
                kind = rec_m.group(3)
                obj_num = start_obj + i
                if kind == b"f":
                    entries[obj_num] = ("free", gen, 0)
                else:
                    if byte_off >= n:
                        return None
                    entries[obj_num] = ("offset", gen, byte_off)
                pos += rec_m.end()
        if self.buf[pos : pos + 7] != b"trailer":
            return None
        pos += 7
        td, _ = _read_pdf_obj(self.buf, pos)
        if not isinstance(td, dict):
            return None
        hybrid_off = td.get("/XRefStm")
        if isinstance(hybrid_off, int) and 0 < hybrid_off < n:
            hybrid_rev = self._parse_xref_stream(hybrid_off)
            if hybrid_rev:
                for k, v in hybrid_rev["entries"].items():
                    entries.setdefault(k, v)
        return {"offset": offset, "entries": entries, "trailer": td}

    def _parse_xref_stream(self, offset: int) -> Optional[Dict[str, Any]]:
        """Parse a PDF 1.5+ `/Type /XRef` cross-reference stream object at `offset`."""
        onum, obj, complete = self._read_indirect_at(offset)
        if onum is None or not complete or not isinstance(obj, _PdfStream):
            return None
        if str(obj.header.get("/Type") or "") != "/XRef":
            return None
        raw, err = _decode_pdf_stream(obj)
        if raw is None:
            self.warnings.append(f"XRef stream {onum} could not be decoded: {err}")
            return None
        w = obj.header.get("/W")
        if not isinstance(w, list) or len(w) != 3 or not all(isinstance(x, int) and x >= 0 for x in w):
            return None
        w0, w1, w2 = int(w[0]), int(w[1]), int(w[2])
        rec_size = w0 + w1 + w2
        if rec_size <= 0:
            return None
        size = int(obj.header.get("/Size") or 0)
        index_raw = obj.header.get("/Index")
        ranges: List[Tuple[int, int]] = []
        if isinstance(index_raw, list) and len(index_raw) >= 2 and len(index_raw) % 2 == 0:
            for j in range(0, len(index_raw), 2):
                ranges.append((int(index_raw[j]), int(index_raw[j + 1])))
        else:
            ranges.append((0, size))

        entries: Dict[int, Tuple[str, int, int]] = {}
        pos = 0
        for start_obj, count in ranges:
            for i in range(count):
                if pos + rec_size > len(raw):
                    return None
                f0 = int.from_bytes(raw[pos : pos + w0], "big") if w0 else 1
                f1 = int.from_bytes(raw[pos + w0 : pos + w0 + w1], "big") if w1 else 0
                f2 = int.from_bytes(raw[pos + w0 + w1 : pos + rec_size], "big") if w2 else 0
                pos += rec_size
                obj_num = start_obj + i
                if f0 == 0:
                    entries[obj_num] = ("free", f2, 0)
                elif f0 == 1:
                    if f1 >= len(self.buf):
                        return None
                    entries[obj_num] = ("offset", f2, f1)
                elif f0 == 2:
                    entries[obj_num] = ("objstm", f1, f2)
        return {"offset": offset, "entries": entries, "trailer": dict(obj.header)}

    def _parse_xref_at(self, offset: int) -> Optional[Dict[str, Any]]:
        rev = self._parse_classic_xref(offset)
        if rev is not None:
            return rev
        return self._parse_xref_stream(offset)

    def _load(self) -> None:
        n = len(self.buf)
        # Check for trailing non-whitespace bytes after final %%EOF (truncated incremental update).
        eof_matches = list(re.finditer(rb"%%EOF\b", self.buf))
        if eof_matches:
            after_last_eof = self.buf[eof_matches[-1].end() :].strip()
            if len(after_last_eof) > 8:
                self.warnings.append(
                    "Trailing bytes after final %%EOF appear to be a malformed/truncated incremental update and were ignored."
                )

        startxref_offsets = [int(m.group(1)) for m in re.finditer(rb"startxref\s+(\d+)", self.buf)]
        revisions_newest_first: List[Dict[str, Any]] = []
        head_rev: Optional[Dict[str, Any]] = None

        for sx_idx in range(len(startxref_offsets) - 1, -1, -1):
            sx_off = startxref_offsets[sx_idx]
            cand = self._parse_xref_at(sx_off)
            if cand is not None:
                head_rev = cand
                if sx_idx < len(startxref_offsets) - 1:
                    self.warnings.append(
                        f"Latest startxref at offset {sx_off} rejected malformed newer incremental revision; rolled back to valid xref."
                    )
                break
            else:
                self.warnings.append(
                    f"Malformed or truncated incremental PDF cross-reference at startxref offset {sx_off}; ignoring incomplete revision."
                )

        if head_rev is not None:
            seen_offsets: Set[int] = set()
            cur: Optional[Dict[str, Any]] = head_rev
            while cur is not None:
                cur_off = cur["offset"]
                if cur_off in seen_offsets:
                    break
                seen_offsets.add(cur_off)
                revisions_newest_first.append(cur)
                prev_off = cur["trailer"].get("/Prev")
                if isinstance(prev_off, int) and 0 <= prev_off < n and prev_off not in seen_offsets:
                    nxt = self._parse_xref_at(prev_off)
                    if nxt is None:
                        self.warnings.append(f"Broken /Prev cross-reference offset {prev_off}; stopped chain cleanly.")
                        break
                    cur = nxt
                else:
                    cur = None

        revisions_oldest_first = list(reversed(revisions_newest_first))
        self.revisions_count = len(revisions_oldest_first)

        # Track per-object history in revision order (oldest -> newest) so later revisions
        # supersede earlier revisions while still allowing fallback if a newer object body is truncated.
        revision_history: Dict[int, List[Tuple[str, int, int]]] = {}
        active_entries: Dict[int, Tuple[str, int, int]] = {}

        if revisions_oldest_first:
            for rev in revisions_oldest_first:
                td = rev["trailer"]
                if isinstance(td, dict) and td.get("/Root"):
                    self.trailer = dict(td)
                for onum, entry in rev["entries"].items():
                    revision_history.setdefault(onum, []).append(entry)
                    if entry[0] == "free":
                        active_entries.pop(onum, None)
                    else:
                        active_entries[onum] = entry

            # Materialize uncompressed objects using latest valid revision per obj_num.
            needed_objstms: Set[int] = set()
            for onum, entry in sorted(active_entries.items()):
                etype, arg1, arg2 = entry
                if etype == "offset":
                    loaded_ok = False
                    # Walk newest -> oldest candidate entries for this obj_num in case latest body is truncated.
                    for cand_entry in reversed(revision_history.get(onum, [])):
                        if cand_entry[0] == "free":
                            loaded_ok = True
                            break
                        if cand_entry[0] == "offset":
                            got_num, val, is_complete = self._read_indirect_at(cand_entry[2], expected_onum=onum)
                            if got_num == onum and is_complete:
                                self.objects[onum] = val
                                loaded_ok = True
                                break
                    if not loaded_ok:
                        self.warnings.append(
                            f"PDF object {onum} at incremental offset could not be parsed cleanly."
                        )
                elif etype == "objstm":
                    needed_objstms.add(arg1)

            # Unpack compressed /ObjStm streams strictly respecting active revision ownership.
            for stm_num in sorted(needed_objstms):
                stm_obj = self.objects.get(stm_num)
                if not (isinstance(stm_obj, _PdfStream) and str(stm_obj.header.get("/Type") or "") == "/ObjStm"):
                    continue
                raw, err = _decode_pdf_stream(stm_obj)
                if raw is None:
                    self.warnings.append(f"Compressed PDF object stream {stm_num} could not be decoded: {err}")
                    continue
                first = int(stm_obj.header.get("/First") or 0)
                n_items = int(stm_obj.header.get("/N") or 0)
                hdr = raw[:first].decode("latin-1", errors="replace").split()
                for idx in range(n_items):
                    if 2 * idx + 1 >= len(hdr):
                        break
                    child_num = int(hdr[2 * idx])
                    child_off = first + int(hdr[2 * idx + 1])
                    act = active_entries.get(child_num)
                    if act and act[0] == "objstm" and act[1] == stm_num:
                        child_val, _ = _read_pdf_obj(raw, child_off)
                        self.objects[child_num] = child_val

        # Secondary fallback if no valid xref table was available (damaged xref PDF).
        if not self.objects or not self.trailer.get("/Root"):
            if revisions_oldest_first:
                self.warnings.append("Falling back to complete top-level object scan ordered by %%EOF sections.")
            eof_cutoffs = [m.end() for m in eof_matches]
            scan_limit = eof_cutoffs[-1] if eof_cutoffs else n
            for m in re.finditer(rb"(?:^|[\r\n])\s*(\d+)\s+(\d+)\s+obj\b", self.buf[:scan_limit]):
                onum = int(m.group(1))
                val, next_pos = _read_pdf_obj(self.buf[:scan_limit], m.end())
                is_complete = b"endobj" in self.buf[m.end() : min(scan_limit, next_pos + 64)]
                if is_complete:
                    self.objects[onum] = val
            for tm in re.finditer(rb"trailer\s*(<<)", self.buf[:scan_limit]):
                td, _ = _read_pdf_obj(self.buf[:scan_limit], tm.start(1))
                if isinstance(td, dict) and td.get("/Root"):
                    self.trailer = td
            if not self.trailer.get("/Root"):
                for obj in self.objects.values():
                    if isinstance(obj, _PdfStream) and str(obj.header.get("/Type")) == "/XRef" and obj.header.get("/Root"):
                        self.trailer = obj.header
            for onum, obj in list(self.objects.items()):
                if isinstance(obj, _PdfStream) and str(obj.header.get("/Type")) == "/ObjStm":
                    raw, err = _decode_pdf_stream(obj)
                    if raw is not None:
                        first = int(obj.header.get("/First") or 0)
                        n_items = int(obj.header.get("/N") or 0)
                        hdr = raw[:first].decode("latin-1", errors="replace").split()
                        for idx in range(n_items):
                            if 2 * idx + 1 >= len(hdr):
                                break
                            child_num = int(hdr[2 * idx])
                            child_off = first + int(hdr[2 * idx + 1])
                            child_val, _ = _read_pdf_obj(raw, child_off)
                            self.objects.setdefault(child_num, child_val)

    def resolve(self, obj: Any) -> Any:
        seen: Set[int] = set()
        cur = obj
        while isinstance(cur, _PdfRef):
            if cur.obj_num in seen:
                return None
            seen.add(cur.obj_num)
            cur = self.objects.get(cur.obj_num)
        return cur


_AGL_GLYPH_MAP: Dict[str, str] = {
    "space": " ",
    "nonbreakingspace": " ",
    "exclam": "!",
    "quotedbl": '"',
    "numbersign": "#",
    "dollar": "$",
    "percent": "%",
    "ampersand": "&",
    "quotesingle": "'",
    "parenleft": "(",
    "parenright": ")",
    "asterisk": "*",
    "asteriskmath": "*",
    "plus": "+",
    "comma": ",",
    "hyphen": "-",
    "sfthyphen": "",
    "period": ".",
    "slash": "/",
    "colon": ":",
    "semicolon": ";",
    "less": "<",
    "equal": "=",
    "greater": ">",
    "question": "?",
    "at": "@",
    "bracketleft": "[",
    "backslash": "\\",
    "bracketright": "]",
    "asciicircum": "^",
    "underscore": "_",
    "grave": "`",
    "braceleft": "{",
    "bar": "|",
    "braceright": "}",
    "asciitilde": "~",
    "quoteleft": "\u2018",
    "quoteright": "\u2019",
    "quotesinglbase": "\u201a",
    "quotedblleft": "\u201c",
    "quotedblright": "\u201d",
    "quotedblbase": '"',
    "guillemotleft": "«",
    "guillemotright": "»",
    "guilsinglleft": "‹",
    "guilsinglright": "›",
    "endash": "–",
    "emdash": "—",
    "afii00208": "—",
    "underscoredbl": "‗",
    "ellipsis": "...",
    "bullet": "•",
    "periodcentered": "·",
    "dagger": "†",
    "daggerdbl": "‡",
    "section": "§",
    "paragraph": "¶",
    "copyright": "©",
    "registered": "®",
    "trademark": "™",
    "degree": "°",
    "plusminus": "±",
    "multiply": "×",
    "divide": "÷",
    "onequarter": "¼",
    "onehalf": "½",
    "threequarters": "¾",
    "Euro": "€",
    "IndianRupee": "₹",
    "rupee": "₹",
    "sterling": "£",
    "yen": "¥",
    "cent": "¢",
    "currency": "¤",
    "Agrave": "À",
    "Aacute": "Á",
    "Acircumflex": "Â",
    "Atilde": "Ã",
    "Adieresis": "Ä",
    "Aring": "Å",
    "AE": "Æ",
    "Ccedilla": "Ç",
    "Egrave": "È",
    "Eacute": "É",
    "Ecircumflex": "Ê",
    "Edieresis": "Ë",
    "Igrave": "Ì",
    "Iacute": "Í",
    "Icircumflex": "Î",
    "Idieresis": "Ï",
    "Ntilde": "Ñ",
    "Ograve": "Ò",
    "Oacute": "Ó",
    "Ocircumflex": "Ô",
    "Otilde": "Õ",
    "Odieresis": "Ö",
    "Ugrave": "Ù",
    "Uacute": "Ú",
    "Ucircumflex": "Û",
    "Udieresis": "Ü",
    "agrave": "à",
    "aacute": "á",
    "acircumflex": "â",
    "atilde": "ã",
    "adieresis": "ä",
    "aring": "å",
    "ae": "æ",
    "amacron": "ā",
    "ccedilla": "ç",
    "egrave": "è",
    "eacute": "é",
    "ecircumflex": "ê",
    "edieresis": "ë",
    "igrave": "ì",
    "iacute": "í",
    "icircumflex": "î",
    "idieresis": "ï",
    "imacron": "ī",
    "ntilde": "ñ",
    "ograve": "ò",
    "oacute": "ó",
    "ocircumflex": "ô",
    "otilde": "õ",
    "odieresis": "ö",
    "sacute": "ś",
    "ugrave": "ù",
    "uacute": "ú",
    "ucircumflex": "û",
    "udieresis": "ü",
    "Alpha": "Α",
    "Beta": "Β",
    "Gamma": "Γ",
    "Delta": "Δ",
    "Epsilon": "Ε",
    "Zeta": "Ζ",
    "Eta": "Η",
    "Theta": "Θ",
    "Iota": "Ι",
    "Kappa": "Κ",
    "Lambda": "Λ",
    "Mu": "Μ",
    "Nu": "Ν",
    "Xi": "Ξ",
    "Omicron": "Ο",
    "Pi": "Π",
    "Rho": "Ρ",
    "Sigma": "Σ",
    "Tau": "Τ",
    "Upsilon": "Υ",
    "Phi": "Φ",
    "Chi": "Χ",
    "Psi": "Ψ",
    "Omega": "Ω",
    ".notdef": "",
    "zero": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}


def _pdf_glyph_name_to_unicode(name: str) -> Optional[str]:
    clean = (name or "").lstrip("/")
    if not clean:
        return None
    if len(clean) == 1 and 32 <= ord(clean) <= 126:
        return clean
    if clean in _AGL_GLYPH_MAP:
        return _AGL_GLYPH_MAP[clean]
    m_uni = re.fullmatch(r"uni([0-9A-Fa-f]{4})", clean)
    if m_uni:
        try:
            return chr(int(m_uni.group(1), 16))
        except ValueError:
            return None
    m_u = re.fullmatch(r"u([0-9A-Fa-f]{4,6})", clean)
    if m_u:
        try:
            return chr(int(m_u.group(1), 16))
        except ValueError:
            return None
    if re.fullmatch(r"H\d{4,6}", clean):
        return ""
    return None


def _parse_font_encoding_cmap(doc: _PdfDoc, fobj: Dict[str, Any]) -> Optional[Tuple[Dict[bytes, str], bool]]:
    """Build byte->Unicode mapping from font /Encoding (/BaseEncoding + /Differences).

    Returns `(mapping, allow_high_fallback)` or `None` for standard WinAnsi/unspecified defaults.
    Custom `/Differences` encodings without `/BaseEncoding /WinAnsiEncoding` must not decode
    unmapped bytes `0x80..0xff` via `cp1252` (which turns unmapped byte `0x80` into a fake Euro sign).
    """
    enc = doc.resolve(fobj.get("/Encoding"))
    if enc is None or str(enc) == "/WinAnsiEncoding":
        return None
    if str(enc) == "/MacRomanEncoding":
        mp = {bytes([b]): bytes([b]).decode("mac_roman", errors="replace") for b in range(32, 256)}
        return mp, False
    if str(enc) in ("/PDFDocEncoding", "/StandardEncoding"):
        mp = {bytes([b]): chr(b) for b in range(32, 127)}
        return mp, False
    if not isinstance(enc, dict):
        return None

    base = str(doc.resolve(enc.get("/BaseEncoding")) or "")
    mp: Dict[bytes, str] = {}
    if base == "/WinAnsiEncoding":
        for b in range(32, 256):
            ch = bytes([b]).decode("cp1252", errors="replace")
            if ch != "\ufffd":
                mp[bytes([b])] = ch
    elif base == "/MacRomanEncoding":
        for b in range(32, 256):
            mp[bytes([b])] = bytes([b]).decode("mac_roman", errors="replace")
    else:
        for b in range(32, 127):
            mp[bytes([b])] = chr(b)

    diffs = doc.resolve(enc.get("/Differences"))
    if isinstance(diffs, list):
        cur_code = 0
        for item in diffs:
            if isinstance(item, int) and not isinstance(item, bool):
                cur_code = item
            elif isinstance(item, str):
                if 0 <= cur_code <= 255:
                    ch = _pdf_glyph_name_to_unicode(item)
                    if ch is not None:
                        mp[bytes([cur_code])] = ch
                cur_code += 1

    return mp, (base == "/WinAnsiEncoding")


def _decode_pdf_text_bytes(
    raw: bytes,
    cmap: Optional[Dict[bytes, str]],
    *,
    allow_high_fallback: bool = True,
) -> str:
    if cmap is not None:
        out: List[str] = []
        i = 0
        key_lens = sorted({len(k) for k in cmap}, reverse=True)
        while i < len(raw):
            matched = False
            for kl in key_lens:
                chunk = raw[i : i + kl]
                if len(chunk) == kl and chunk in cmap:
                    out.append(cmap[chunk])
                    i += kl
                    matched = True
                    break
            if not matched:
                b = raw[i]
                if 32 <= b <= 126:
                    out.append(chr(b))
                elif allow_high_fallback and b >= 160:
                    out.append(bytes([b]).decode("cp1252", errors="replace"))
                i += 1
        return "".join(out)
    # UTF-16BE BOM inside PDF string
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    return raw.decode("cp1252", errors="replace")


def _mul_affine(m1: List[float], m2: List[float]) -> List[float]:
    """Multiply two 2D PDF affine matrices [a, b, c, d, e, f]."""
    return [
        m1[0] * m2[0] + m1[1] * m2[2],
        m1[0] * m2[1] + m1[1] * m2[3],
        m1[2] * m2[0] + m1[3] * m2[2],
        m1[2] * m2[1] + m1[3] * m2[3],
        m1[4] * m2[0] + m1[5] * m2[2] + m2[4],
        m1[4] * m2[1] + m1[5] * m2[3] + m2[5],
    ]


def _estimate_pdf_text_width(text: str, font_size: float) -> float:
    """Estimate horizontal advance width in user units to distinguish kerning splits from word gaps."""
    if not text:
        return 0.0
    total = 0.0
    for ch in text:
        if ch == " ":
            total += 0.28
        elif ch in "iIljft.,;:'!|":
            total += 0.30
        elif ch in "mwMWGOQ@#%":
            total += 0.78
        elif ch.isupper():
            total += 0.66
        elif ch.isdigit():
            total += 0.54
        else:
            total += 0.48
    return total * max(1.0, abs(font_size))


def _decode_pdf_meta_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, bytes):
        if val.startswith(b"\xfe\xff"):
            return val[2:].decode("utf-16-be", errors="replace").rstrip("\x00")
        return val.decode("latin-1", errors="replace").rstrip("\x00")
    s = str(val)
    return s if s else None


def inspect_pdf_signatures(
    doc: _PdfDoc,
    root: Dict[str, Any],
    leaf_pages: List[Tuple[Dict[str, Any], Dict[str, Any]]],
) -> Tuple[bool, List[Dict[str, Any]], int]:
    """Expose read-only AcroForm / page annotation digital signature metadata (no crypto verification)."""
    acro = doc.resolve(root.get("/AcroForm"))
    acro_present = isinstance(acro, dict)
    total_annots = 0
    widget_dicts: List[Tuple[Optional[int], Dict[str, Any]]] = []
    seen_sig_keys: Set[Tuple[Optional[str], Optional[str], Optional[str]]] = set()

    page_obj_map = {id(pdict): pno for pno, (pdict, _pres) in enumerate(leaf_pages, start=1)}

    for pno, (pdict, _pres) in enumerate(leaf_pages, start=1):
        annots = doc.resolve(pdict.get("/Annots"))
        if not isinstance(annots, list):
            continue
        for aref in annots:
            aobj = doc.resolve(aref)
            if isinstance(aobj, dict):
                total_annots += 1
                if str(doc.resolve(aobj.get("/FT")) or "") == "/Sig":
                    widget_dicts.append((pno, aobj))

    if acro_present:
        fields = doc.resolve(acro.get("/Fields"))
        if isinstance(fields, list):
            stack = list(fields)
            while stack:
                fref = stack.pop(0)
                fobj = doc.resolve(fref)
                if not isinstance(fobj, dict):
                    continue
                kids = doc.resolve(fobj.get("/Kids"))
                if isinstance(kids, list):
                    stack.extend(kids)
                if str(doc.resolve(fobj.get("/FT")) or "") == "/Sig":
                    p_resolved = doc.resolve(fobj.get("/P"))
                    p_idx = page_obj_map.get(id(p_resolved)) if isinstance(p_resolved, dict) else None
                    widget_dicts.append((p_idx, fobj))

    signatures: List[Dict[str, Any]] = []
    for p_idx, wdict in widget_dicts:
        vobj = doc.resolve(wdict.get("/V"))
        sig_dict = vobj if isinstance(vobj, dict) else {}
        field_name = _decode_pdf_meta_str(doc.resolve(wdict.get("/T")))
        signer_name = _decode_pdf_meta_str(doc.resolve(sig_dict.get("/Name")))
        signing_time = _decode_pdf_meta_str(doc.resolve(sig_dict.get("/M")))
        subfilter = str(doc.resolve(sig_dict.get("/SubFilter")) or "") or None
        filt = str(doc.resolve(sig_dict.get("/Filter")) or "") or None
        reason = _decode_pdf_meta_str(doc.resolve(sig_dict.get("/Reason")))
        br_raw = doc.resolve(sig_dict.get("/ByteRange"))
        byte_range = [int(x) for x in br_raw] if isinstance(br_raw, list) and all(isinstance(x, int) for x in br_raw) else None
        rect_raw = doc.resolve(wdict.get("/Rect"))
        rect = [float(x) for x in rect_raw] if isinstance(rect_raw, list) else None

        dedup_key = (field_name, signer_name, signing_time)
        if dedup_key in seen_sig_keys:
            # Prefer non-None page number if second entry has it.
            if p_idx is not None:
                for prev in signatures:
                    if (prev.get("field_name"), prev.get("signer_name"), prev.get("signing_time")) == dedup_key and prev.get("page") is None:
                        prev["page"] = p_idx
            continue
        seen_sig_keys.add(dedup_key)
        signatures.append(
            {
                "field_name": field_name,
                "page": p_idx,
                "signer_name": signer_name,
                "signing_time": signing_time,
                "subfilter": subfilter,
                "filter": filt,
                "reason": reason,
                "byte_range": byte_range,
                "rect": rect,
                "cryptographically_verified": False,
                "verification_note": "Digital signature metadata preserved from PDF revision; cryptographic verification is not performed locally.",
            }
        )
    return acro_present, signatures, total_annots


def _extract_content_text_and_media(
    doc: _PdfDoc,
    stream_bytes: bytes,
    resources: Dict[str, Any],
    *,
    depth: int = 0,
) -> Tuple[str, bool, List[str]]:
    """Interpret PDF content stream operators cleanly; detect image XObjects even inside Form XObjects."""
    if depth > 4:
        return "", False, ["Form XObject recursion depth exceeded."]

    warnings: List[str] = []
    has_image = False

    # Check direct /XObject resources
    xobjs = doc.resolve(resources.get("/XObject"))
    font_cmaps: Dict[str, Dict[bytes, str]] = {}
    font_high_fallback: Dict[str, bool] = {}
    fonts_dict = doc.resolve(resources.get("/Font"))
    if isinstance(fonts_dict, dict):
        for fname, fref in fonts_dict.items():
            fobj = doc.resolve(fref)
            if isinstance(fobj, dict):
                tu = doc.resolve(fobj.get("/ToUnicode"))
                if isinstance(tu, _PdfStream):
                    cmap_raw, cmap_err = _decode_pdf_stream(tu)
                    if cmap_raw:
                        font_cmaps[fname] = _parse_tounicode_cmap(cmap_raw)
                        font_high_fallback[fname] = True
                    elif cmap_err:
                        warnings.append(f"Font {fname} ToUnicode stream decode failed: {cmap_err}")
                if fname not in font_cmaps:
                    enc_parsed = _parse_font_encoding_cmap(doc, fobj)
                    if enc_parsed is not None:
                        font_cmaps[fname], font_high_fallback[fname] = enc_parsed

    if isinstance(xobjs, dict):
        for _xname, xref in xobjs.items():
            xobj = doc.resolve(xref)
            if isinstance(xobj, _PdfStream) and str(xobj.header.get("/Subtype")) == "/Image":
                has_image = True

    tokens: List[Any] = []
    n = len(stream_bytes)
    pos = 0
    while pos < n:
        ch = stream_bytes[pos]
        if ch in _WS_BYTES:
            pos += 1
            continue
        if ch == 37:  # comment
            while pos < n and stream_bytes[pos] not in (10, 13):
                pos += 1
            continue
        if ch in (40, 60, 91, 47):
            val, pos = _read_pdf_obj(stream_bytes, pos)
            tokens.append(val)
        else:
            start = pos
            while pos < n and stream_bytes[pos] not in _WS_BYTES and stream_bytes[pos] not in _DELIM_BYTES:
                pos += 1
            if pos == start:
                pos += 1
                continue
            tok = stream_bytes[start:pos].decode("latin-1")
            if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)", tok):
                tokens.append(float(tok) if "." in tok else int(tok))
            else:
                tokens.append(tok)

    out_chunks: List[str] = []
    active_font: Optional[str] = None
    font_size: float = 12.0
    in_bt = False

    # Graphics CTM stack and text positioning state (persists baseline anchor across ET -> BT!).
    ctm: List[float] = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    ctm_stack: List[List[float]] = []
    tm: List[float] = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    lm: List[float] = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    leading: float = 0.0

    anchor_y: Optional[float] = None
    anchor_fsize: float = 12.0
    pen_x: Optional[float] = None
    explicit_newline_pending: bool = False

    def _current_pos_and_size() -> Tuple[float, float, float]:
        ux = ctm[0] * tm[4] + ctm[2] * tm[5] + ctm[4]
        uy = ctm[1] * tm[4] + ctm[3] * tm[5] + ctm[5]
        tm_scale_y = math.hypot(tm[2], tm[3]) or 1.0
        ctm_scale_y = math.hypot(ctm[2], ctm[3]) or 1.0
        eff_size = max(1.0, abs(font_size) * tm_scale_y * ctm_scale_y)
        return ux, uy, eff_size

    def _emit_segment(decoded: str, *, force_newline: bool = False, advance_x_only: float = 0.0) -> None:
        nonlocal anchor_y, anchor_fsize, pen_x, explicit_newline_pending
        if not decoded and advance_x_only == 0.0:
            return
        cur_x, cur_y, cur_fsize = _current_pos_and_size()
        if not decoded:
            if pen_x is not None:
                pen_x += advance_x_only * (cur_fsize / 1000.0)
            return

        need_newline = False
        is_superscript = False
        if force_newline or explicit_newline_pending:
            need_newline = bool(out_chunks)
        elif anchor_y is not None:
            dy = abs(cur_y - anchor_y)
            ref_size = max(anchor_fsize, cur_fsize)
            if cur_fsize <= 0.78 * anchor_fsize and dy <= 0.65 * ref_size:
                # Inline superscript/subscript (e.g. footnote '1' or ordinal 'th'): keep main line anchor.
                is_superscript = True
            elif dy >= 2.0:
                need_newline = True

        explicit_newline_pending = False

        if need_newline:
            if out_chunks and not out_chunks[-1].endswith("\n"):
                out_chunks.append("\n")
            anchor_y = cur_y
            anchor_fsize = cur_fsize
            pen_x = cur_x
        else:
            if anchor_y is None:
                anchor_y = cur_y
                anchor_fsize = cur_fsize
            elif not is_superscript and cur_fsize >= anchor_fsize * 0.9:
                anchor_y = cur_y
                anchor_fsize = cur_fsize

            if out_chunks and not out_chunks[-1].endswith((" ", "\n")):
                prev_ch = out_chunks[-1][-1]
                first_ch = decoded[0]
                no_space_before = first_ch in " \t\n.,;:)!?%]}'\u2019\u201d"
                no_space_after = prev_ch in " \t\n([{\"\u2018\u201c/"
                if not no_space_before and not no_space_after:
                    suppress_super_ord = (
                        is_superscript
                        and prev_ch.isdigit()
                        and decoded.strip().lower() in ("st", "nd", "rd", "th")
                        and (pen_x is None or (cur_x - pen_x) <= 0.45 * anchor_fsize)
                    )
                    if not suppress_super_ord:
                        if pen_x is not None:
                            gap = cur_x - pen_x
                            if gap > 0.18 * ref_fsize_for_gap(anchor_fsize, cur_fsize) or gap < -2.0 * ref_fsize_for_gap(anchor_fsize, cur_fsize):
                                out_chunks.append(" ")
                        elif cur_x != 0.0:
                            out_chunks.append(" ")

        out_chunks.append(decoded)
        w = _estimate_pdf_text_width(decoded, cur_fsize)
        tm[4] += w / max(0.01, math.hypot(ctm[0], ctm[1]))
        pen_x = (cur_x + w) if (pen_x is None or need_newline or cur_x >= pen_x - 2.0 * cur_fsize) else (pen_x + w)

    def ref_fsize_for_gap(a_sz: float, c_sz: float) -> float:
        return max(1.0, min(a_sz, c_sz))

    operands: List[Any] = []
    for tok in tokens:
        if not isinstance(tok, str) or isinstance(tok, _PdfName):
            operands.append(tok)
            continue

        if tok == "q":
            ctm_stack.append(list(ctm))
            operands.clear()
        elif tok == "Q":
            if ctm_stack:
                ctm = ctm_stack.pop()
            operands.clear()
        elif tok == "cm" and len(operands) >= 6:
            try:
                m = [float(x) for x in operands[-6:]]
                ctm = _mul_affine(m, ctm)
            except Exception:
                pass
            operands.clear()
        elif tok == "BT":
            in_bt = True
            tm = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
            lm = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
            operands.clear()
        elif tok == "ET":
            in_bt = False
            operands.clear()
        elif tok == "Tf" and len(operands) >= 2:
            active_font = str(operands[-2])
            if isinstance(operands[-1], (int, float)):
                font_size = float(operands[-1])
            operands.clear()
        elif tok == "TL" and operands and isinstance(operands[-1], (int, float)):
            leading = float(operands[-1])
            operands.clear()
        elif tok in ("Td", "TD") and in_bt and len(operands) >= 2:
            if isinstance(operands[-2], (int, float)) and isinstance(operands[-1], (int, float)):
                dx, dy = float(operands[-2]), float(operands[-1])
                if tok == "TD":
                    leading = -dy
                new_x = lm[4] + lm[0] * dx + lm[2] * dy
                new_y = lm[5] + lm[1] * dx + lm[3] * dy
                lm = [lm[0], lm[1], lm[2], lm[3], new_x, new_y]
                tm = list(lm)
            operands.clear()
        elif tok == "T*" and in_bt:
            dy = -leading
            new_x = lm[4] + lm[2] * dy
            new_y = lm[5] + lm[3] * dy
            lm = [lm[0], lm[1], lm[2], lm[3], new_x, new_y]
            tm = list(lm)
            if abs(dy) < 0.1:
                explicit_newline_pending = True
            operands.clear()
        elif tok == "Tm" and in_bt and len(operands) >= 6:
            try:
                vals = [float(x) for x in operands[-6:]]
                tm = list(vals)
                lm = list(vals)
            except Exception:
                pass
            operands.clear()
        elif tok == "Tj" and operands and isinstance(operands[-1], bytes):
            cmap = font_cmaps.get(active_font or "")
            allow_fb = font_high_fallback.get(active_font or "", True)
            _emit_segment(_decode_pdf_text_bytes(operands[-1], cmap, allow_high_fallback=allow_fb))
            operands.clear()
        elif tok == "'" and operands and isinstance(operands[-1], bytes):
            dy = -leading
            lm[4] += lm[2] * dy
            lm[5] += lm[3] * dy
            tm = list(lm)
            cmap = font_cmaps.get(active_font or "")
            allow_fb = font_high_fallback.get(active_font or "", True)
            _emit_segment(_decode_pdf_text_bytes(operands[-1], cmap, allow_high_fallback=allow_fb), force_newline=True)
            operands.clear()
        elif tok == '"' and len(operands) >= 3 and isinstance(operands[-1], bytes):
            dy = -leading
            lm[4] += lm[2] * dy
            lm[5] += lm[3] * dy
            tm = list(lm)
            cmap = font_cmaps.get(active_font or "")
            allow_fb = font_high_fallback.get(active_font or "", True)
            _emit_segment(_decode_pdf_text_bytes(operands[-1], cmap, allow_high_fallback=allow_fb), force_newline=True)
            operands.clear()
        elif tok == "TJ" and operands and isinstance(operands[-1], list):
            cmap = font_cmaps.get(active_font or "")
            allow_fb = font_high_fallback.get(active_font or "", True)
            # Concatenate string pieces + kerning gaps cleanly on the same text segment.
            buf_parts: List[str] = []
            for item in operands[-1]:
                if isinstance(item, bytes):
                    buf_parts.append(_decode_pdf_text_bytes(item, cmap, allow_high_fallback=allow_fb))
                elif isinstance(item, (int, float)) and float(item) <= -180.0:
                    if buf_parts and not buf_parts[-1].endswith((" ", "\n")):
                        buf_parts.append(" ")
            joined = "".join(buf_parts)
            if joined:
                _emit_segment(joined)
            operands.clear()
        elif tok == "Do" and operands and isinstance(operands[-1], _PdfName) and isinstance(xobjs, dict):
            xname = str(operands[-1])
            xobj = doc.resolve(xobjs.get(xname))
            if isinstance(xobj, _PdfStream):
                subtype = str(xobj.header.get("/Subtype"))
                if subtype == "/Image":
                    has_image = True
                elif subtype == "/Form":
                    f_bytes, f_err = _decode_pdf_stream(xobj)
                    if f_bytes:
                        sub_res = doc.resolve(xobj.header.get("/Resources")) or resources
                        sub_txt, sub_img, sub_warn = _extract_content_text_and_media(
                            doc, f_bytes, sub_res if isinstance(sub_res, dict) else resources, depth=depth + 1
                        )
                        if sub_txt.strip():
                            if out_chunks and not out_chunks[-1].endswith("\n"):
                                out_chunks.append("\n")
                            out_chunks.append(sub_txt)
                            anchor_y = None
                            pen_x = None
                        if sub_img:
                            has_image = True
                        warnings.extend(sub_warn)
                    elif f_err:
                        warnings.append(f"Form XObject {xname} could not be decoded: {f_err}")
            operands.clear()
        else:
            operands.clear()

    raw_text = "".join(out_chunks)
    # Clean null bytes & collapse trailing horizontal spaces while keeping line breaks crisp.
    raw_text = raw_text.replace("\x00", "")
    lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in raw_text.splitlines()]
    clean_lines: List[str] = []
    for ln in lines:
        if ln or (clean_lines and clean_lines[-1] != ""):
            clean_lines.append(ln)
    return "\n".join(clean_lines).strip(), has_image, warnings


def _ingest_pdf(data: bytes, filename: str) -> Dict[str, Any]:
    """Parse digital PDF pages into `=== Page N ===` markers and flag unread/scanned pages."""
    warnings: List[str] = []
    ocr_failures: List[Dict[str, Any]] = []
    unread_pages: List[Dict[str, Any]] = []

    if not data:
        return {"ok": False, "error": f"Uploaded PDF file {filename!r} is empty (0 bytes)."}
    if not data.lstrip().startswith(b"%PDF-"):
        return {"ok": False, "error": f"Invalid PDF file {filename!r}: missing %PDF- header."}

    try:
        doc = _PdfDoc(data)
    except Exception as exc:
        return {"ok": False, "error": f"Failed to parse PDF container in {filename!r}: {exc}"}

    warnings.extend(doc.warnings)
    if doc.trailer.get("/Encrypt"):
        return {
            "ok": False,
            "error": f"PDF file {filename!r} is encrypted/password-protected and cannot be decrypted locally.",
        }

    root = doc.resolve(doc.trailer.get("/Root"))
    if not isinstance(root, dict):
        return {"ok": False, "error": f"Malformed PDF {filename!r}: missing catalog /Root object."}

    pages_root = doc.resolve(root.get("/Pages"))
    if not isinstance(pages_root, dict):
        return {"ok": False, "error": f"Malformed PDF {filename!r}: missing /Pages tree."}

    leaf_pages: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    visited: Set[int] = set()

    def _walk_pages(node_ref: Any, inherited_res: Dict[str, Any]) -> None:
        if isinstance(node_ref, _PdfRef):
            if node_ref.obj_num in visited:
                return
            visited.add(node_ref.obj_num)
        node = doc.resolve(node_ref)
        if not isinstance(node, dict):
            return
        res_here = dict(inherited_res)
        own_res = doc.resolve(node.get("/Resources"))
        if isinstance(own_res, dict):
            for k, v in own_res.items():
                if k in ("/Font", "/XObject") and isinstance(doc.resolve(res_here.get(k)), dict) and isinstance(doc.resolve(v), dict):
                    merged_sub = dict(doc.resolve(res_here[k]))
                    merged_sub.update(doc.resolve(v))
                    res_here[k] = merged_sub
                else:
                    res_here[k] = v

        ntype = str(node.get("/Type") or "")
        kids = doc.resolve(node.get("/Kids"))
        if isinstance(kids, list) and ntype != "/Page":
            for kr in kids:
                _walk_pages(kr, res_here)
        elif ntype == "/Page" or kids is None:
            leaf_pages.append((node, res_here))

    _walk_pages(root.get("/Pages"), {})
    if not leaf_pages:
        return {"ok": False, "error": f"PDF {filename!r} contains 0 pages."}

    text_blocks: List[str] = []
    pages_read: List[int] = []
    for pno, (pdict, pres) in enumerate(leaf_pages, start=1):
        c_val = doc.resolve(pdict.get("/Contents"))
        streams: List[_PdfStream] = []
        if isinstance(c_val, _PdfStream):
            streams = [c_val]
        elif isinstance(c_val, list):
            for cr in c_val:
                cs = doc.resolve(cr)
                if isinstance(cs, _PdfStream):
                    streams.append(cs)

        page_chunks: List[str] = []
        page_has_image = False
        stream_errors: List[str] = []
        for st in streams:
            raw_s, s_err = _decode_pdf_stream(st)
            if s_err:
                stream_errors.append(s_err)
                continue
            if raw_s is not None:
                ptxt, himg, pwarn = _extract_content_text_and_media(doc, raw_s, pres)
                if ptxt:
                    page_chunks.append(ptxt)
                if himg:
                    page_has_image = True
                warnings.extend(f"Page {pno}: {w}" for w in pwarn)

        if not streams:
            xobjs = doc.resolve(pres.get("/XObject"))
            if isinstance(xobjs, dict):
                for xr in xobjs.values():
                    xo = doc.resolve(xr)
                    if isinstance(xo, _PdfStream) and str(xo.header.get("/Subtype")) == "/Image":
                        page_has_image = True

        combined_page = "\n".join(c for c in page_chunks if c).strip()
        if combined_page:
            pages_read.append(pno)
            text_blocks.append(f"=== Page {pno} ===\n{combined_page}\n")
            if page_has_image and len(combined_page) < 40:
                warnings.append(
                    f"Page {pno} contains embedded image XObject(s) and minimal selectable text ({len(combined_page)} chars); image text was not OCR'd."
                )
        else:
            if page_has_image:
                why = _OCR_REASON
                ocr_failures.append({"page": pno, "why": why})
            elif stream_errors:
                why = f"Unsupported or corrupted content stream on Page {pno}: {'; '.join(stream_errors)}"
                warnings.append(why)
            else:
                why = f"No extractable text found on Page {pno}."
                warnings.append(why)
            unread_pages.append({"page": pno, "why": why})
            text_blocks.append(f"=== Page {pno}: NOT READ ({why}); nothing from it is here ===\n")

    acroform_present, pdf_signatures, annotations_count = inspect_pdf_signatures(doc, root, leaf_pages)
    return {
        "ok": True,
        "pages": len(leaf_pages),
        "pages_read": pages_read,
        "unread_pages": unread_pages,
        "ocr_failures": ocr_failures,
        "warnings": warnings,
        "text": "\n".join(text_blocks).strip() + "\n",
        "revisions_count": doc.revisions_count,
        "acroform_present": acroform_present,
        "annotations_count": annotations_count,
        "pdf_signatures": pdf_signatures,
    }


# ── Unified Public Ingestion Entrypoint ──────────────────────────────────────


def ingest_uploaded_file(
    filename: str,
    data: bytes,
    *,
    doc_id: str = "doc1",
    upload_id: str = "upl_1",
) -> Dict[str, Any]:
    """Parse an uploaded file into normalized `FORMAT.md` structure and coverage metadata."""
    clean_name = os.path.basename((filename or "uploaded_document").strip()) or "uploaded_document"
    ext = os.path.splitext(clean_name)[1].lower()
    size_bytes = len(data)
    digest = _sha256_hex(data)

    base_meta: Dict[str, Any] = {
        "upload_id": upload_id,
        "doc_id": doc_id,
        "filename": clean_name,
        "extension": ext,
        "size_bytes": size_bytes,
        "sha256": digest,
        "ocr_capability": "none_installed",
        "supported": False,
        "parsing_status": "unsupported",
        "format": None,
        "pages_total": None,
        "pages_read": [],
        "pages_not_read": [],
        "ocr_failures": [],
        "parsing_warnings": [],
        "parsing_errors": [],
        "text_preview": "",
        "document": None,
    }

    if size_bytes > MAX_UPLOAD_BYTES:
        base_meta["parsing_status"] = "failed"
        base_meta["parsing_errors"].append(
            f"File size ({size_bytes:,} bytes) exceeds 20 MB per-file upload limit."
        )
        return base_meta

    if ext in (".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"):
        base_meta["parsing_warnings"].append(
            f"Image format ({ext}) cannot be processed locally because no OCR engine is installed."
        )
        base_meta["parsing_errors"].append(
            f"Unsupported image upload {clean_name!r}: raster OCR is not available in this environment."
        )
        return base_meta

    if ext not in SUPPORTED_UPLOAD_EXTENSIONS:
        base_meta["parsing_errors"].append(
            f"Unsupported file format {ext or '(none)'!r}. Supported formats: PDF (digital text), DOCX, TXT, MD."
        )
        return base_meta

    base_meta["supported"] = True

    if ext in (".txt", ".md"):
        txt, warns, err = _decode_plain_text(data, clean_name)
        base_meta["parsing_warnings"].extend(warns)
        if err or txt is None:
            base_meta["parsing_status"] = "failed"
            base_meta["parsing_errors"].append(err or f"Unable to read {clean_name!r}.")
            return base_meta
        doc_obj = {
            "id": doc_id,
            "name": clean_name,
            "format": "text_file",
            "provenance": "uploaded",
            "pages": None,
            "unread_pages": [],
            "text": txt,
        }
        base_meta.update(
            {
                "parsing_status": "parsed",
                "format": "text_file",
                "text_preview": txt[:1200],
                "document": doc_obj,
            }
        )
        return base_meta

    if ext == ".docx":
        txt, warns, err = _ingest_docx(data, clean_name)
        base_meta["parsing_warnings"].extend(warns)
        if err or txt is None:
            base_meta["parsing_status"] = "failed"
            base_meta["parsing_errors"].append(err or f"Unable to parse DOCX {clean_name!r}.")
            return base_meta
        doc_obj = {
            "id": doc_id,
            "name": clean_name,
            "format": "docx",
            "provenance": "uploaded",
            "pages": None,
            "unread_pages": [],
            "text": txt,
        }
        base_meta.update(
            {
                "parsing_status": "parsed",
                "format": "docx",
                "text_preview": txt[:1200],
                "document": doc_obj,
            }
        )
        return base_meta

    # PDF path
    pdf_res = _ingest_pdf(data, clean_name)
    if not pdf_res.get("ok"):
        base_meta["parsing_status"] = "failed"
        base_meta["parsing_errors"].append(str(pdf_res.get("error") or f"Failed to parse PDF {clean_name!r}."))
        return base_meta

    pages_total = int(pdf_res["pages"])
    pages_read = list(pdf_res["pages_read"])
    unread_pages = list(pdf_res["unread_pages"])
    ocr_failures = list(pdf_res["ocr_failures"])
    warns = list(pdf_res["warnings"])

    if not pages_read:
        status = "unreadable"
        warns.append(
            f"All {pages_total} page(s) in {clean_name!r} yielded zero readable text; document cannot be reviewed reliably."
        )
    elif unread_pages:
        status = "partial"
    else:
        status = "parsed"

    doc_obj = {
        "id": doc_id,
        "name": clean_name,
        "format": "pdf",
        "provenance": "uploaded",
        "pages": pages_total,
        "unread_pages": unread_pages,
        "text": pdf_res["text"],
    }
    base_meta.update(
        {
            "parsing_status": status,
            "format": "pdf",
            "pages_total": pages_total,
            "pages_read": pages_read,
            "pages_not_read": unread_pages,
            "ocr_failures": ocr_failures,
            "parsing_warnings": warns,
            "text_preview": pdf_res["text"][:1500],
            "pdf_revisions_count": pdf_res.get("revisions_count", 1),
            "acroform_present": bool(pdf_res.get("acroform_present", False)),
            "annotations_count": int(pdf_res.get("annotations_count", 0)),
            "pdf_signatures": list(pdf_res.get("pdf_signatures") or []),
            "document": doc_obj,
        }
    )
    return base_meta


def build_case_from_uploads(
    uploads: List[Dict[str, Any]],
    *,
    case_id: str,
    request_text: Optional[str] = None,
    acting_for: Optional[str] = None,
    reply_language: str = "english",
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Build a valid `FORMAT.md` `case` payload from parsed upload records without skipping/faking docs."""
    usable_docs: List[Dict[str, Any]] = []
    skipped_docs: List[Dict[str, Any]] = []

    next_idx = 1
    for rec in uploads:
        doc = rec.get("document")
        if doc is None:
            skipped_docs.append(
                {
                    "upload_id": rec.get("upload_id"),
                    "filename": rec.get("filename"),
                    "reason": "; ".join(rec.get("parsing_errors") or rec.get("parsing_warnings") or ["Parsing failed"]),
                    "parsing_status": rec.get("parsing_status"),
                }
            )
            continue
        doc_copy = dict(doc)
        doc_copy["id"] = f"doc{next_idx}"
        next_idx += 1
        usable_docs.append(doc_copy)

    req_txt = (request_text or "").strip() or (
        "Review this uploaded legal document thoroughly for legal accuracy, statutory compliance, limitation deadlines, and drafting consistency."
    )
    clean_acting = (acting_for or "").strip() or None
    lang = (reply_language or "english").strip().lower() or "english"

    case = {
        "case_id": case_id,
        "request": {
            "text": req_txt,
            "via": "typed",
            "focus": "full",
            "side": clean_acting,
        },
        "context": {
            "today": date.today().isoformat(),
            "account_role": "advocate",
            "reply_language": lang,
            "router": None,
            "case_file": {"acting_for": clean_acting, "facts": []} if clean_acting else None,
            "previous_review": None,
            "chat_so_far": [],
        },
        "documents": usable_docs,
    }
    return case, skipped_docs
