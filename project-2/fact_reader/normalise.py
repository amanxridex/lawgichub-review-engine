"""Pure-stdlib Indian legal value normalisation and multilingual draft mention extraction."""
from __future__ import annotations

import functools
import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

_DIGIT_BLOCKS = (0x0966, 0x09E6, 0x0AE6, 0x0A66, 0x0CE6, 0x0BE6, 0x0C66, 0x0D66)
_DEV_DIGITS = str.maketrans(
    "".join(chr(base + i) for base in _DIGIT_BLOCKS for i in range(10)),
    "0123456789" * len(_DIGIT_BLOCKS),
)
_PUNCT = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-", "\u00a0": " "})

MONTH_MAP: Dict[str, int] = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
    # Hindi & Marathi months (including common orthography variants)
    "जनवरी": 1, "जानेवारी": 1,
    "फरवरी": 2, "फ़रवरी": 2, "फेब्रुवारी": 2, "फ़ेब्रुवारी": 2,
    "मार्च": 3, "अप्रैल": 4, "एप्रिल": 4, "मई": 5, "मे": 5,
    "जून": 6, "जुलाई": 7, "जुलै": 7,
    "अगस्त": 8, "आगस्ट": 8, "ऑगस्ट": 8, "ओगस्ट": 8,
    "सितंबर": 9, "सितम्बर": 9, "सप्टेंबर": 9, "सप्टेम्बर": 9, "सेप्टेंबर": 9,
    "अक्टूबर": 10, "अक्तूबर": 10, "ऑक्टोबर": 10, "ऑक्टोबर": 10, "आक्टोबर": 10,
    "नवंबर": 11, "नवम्बर": 11, "नोव्हेंबर": 11, "नोव्हेम्बर": 11,
    "दिसंबर": 12, "दिसम्बर": 12, "डिसेंबर": 12, "डिसेम्बर": 12,
}

_ENG_UNITS: Dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_ENG_DAY_WORDS: Dict[str, int] = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
    "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12,
    "thirteenth": 13, "fourteenth": 14, "fifteenth": 15, "sixteenth": 16,
    "seventeenth": 17, "eighteenth": 18, "nineteenth": 19, "twentieth": 20,
    "twenty-first": 21, "twenty first": 21, "twenty-second": 22, "twenty second": 22,
    "twenty-third": 23, "twenty third": 23, "twenty-fourth": 24, "twenty fourth": 24,
    "twenty-fifth": 25, "twenty fifth": 25, "twenty-sixth": 26, "twenty sixth": 26,
    "twenty-seventh": 27, "twenty seventh": 27, "twenty-eighth": 28, "twenty eighth": 28,
    "twenty-ninth": 29, "twenty ninth": 29, "thirtieth": 30,
    "thirty-first": 31, "thirty first": 31,
}
_ENG_SCALES: Dict[str, int] = {
    "hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000,
    "lac": 100000, "lacs": 100000, "crore": 10000000, "crores": 10000000,
}

_HI_NUM_WORDS: Dict[str, int] = {
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "सहा": 6,
    "सात": 7, "आठ": 8, "नौ": 9, "नऊ": 9, "दस": 10, "दहा": 10, "ग्यारह": 11, "बारह": 12,
    "तेरह": 13, "चौदह": 14, "पंद्रह": 15, "पन्द्रह": 15, "सोलह": 16, "सत्रह": 17, "अठारह": 18,
    "उन्नीस": 19, "बीस": 20, "इक्कीस": 21, "बाईस": 22, "तेईस": 23, "चौबीस": 24, "पच्चीस": 25,
    "छब्बीस": 26, "सत्ताईस": 27, "अट्ठाईस": 28, "उनतीस": 29, "तीस": 30, "इकतीस": 31, "बत्तीस": 32,
    "तैंतीस": 33, "चौंतीस": 34, "पैंतीस": 35, "छत्तीस": 36, "सैंतीस": 37, "अड़तीस": 38, "उनतालीस": 39,
    "चालीस": 40, "चाळीस": 40, "इकतालीस": 41, "बयालीस": 42, "तैंतालीस": 43, "चवालीस": 44, "पैंतालीस": 45,
    "छियालीस": 46, "सैंतालीस": 47, "अड़तालीस": 48, "उनचास": 49, "पचास": 50, "इक्यावन": 51, "बावन": 52,
    "तिरपन": 53, "चौवन": 54, "पचपन": 55, "छप्पन": 56, "सत्तावन": 57, "अट्ठावन": 58, "उनसठ": 59,
    "साठ": 60, "इकसठ": 61, "बासठ": 62, "तिरसठ": 63, "चौंसठ": 64, "पैंसठ": 65, "छियासठ": 66,
    "सड़सठ": 67, "अड़सठ": 68, "उनहत्तर": 69, "सत्तर": 70, "इकहत्तर": 71, "बहत्तर": 72, "तिहत्तर": 73,
    "चौहत्तर": 74, "पचहत्तर": 75, "छिहत्तर": 76, "सतहत्तर": 77, "अठहत्तर": 78, "उनासी": 79,
    "अस्सी": 80, "इक्यासी": 81, "बयासी": 82, "तिरासी": 83, "चौरासी": 84, "पचासी": 85, "छियासी": 86,
    "सत्तासी": 87, "अट्ठासी": 88, "नवासी": 89, "नब्बे": 90, "इक्यानबे": 91, "बानबे": 92, "तिरानबे": 93,
    "चौरानबे": 94, "पचानबे": 95, "छियानबे": 96, "सत्तानबे": 97, "अट्ठानबे": 98, "निन्यानबे": 99,
}
_HI_FRAC_WORDS: Dict[str, float] = {
    "डेढ़": 1.5, "डेढ": 1.5, "ढाई": 2.5, "सवा": 1.25, "आधा": 0.5,
}
_HI_SCALES: Dict[str, int] = {
    "सौ": 100, "हजार": 1000, "हज़ार": 1000,
    "लाख": 100000, "करोड़": 10000000, "करोड": 10000000, "कोटी": 10000000, "कोटि": 10000000,
}

# Mirrors and extends trial_kit.text._ACTS cleanly
ACT_ALIASES: List[Tuple[str, str]] = [
    ("bharatiya nagarik suraksha sanhita", "bnss"),
    ("bharatiya nyaya sanhita", "bns"),
    ("bharatiya sakshya adhiniyam", "bsa"),
    ("punjab registration of money lenders act", "prmla"),
    ("punjab registration of money-lenders act", "prmla"),
    ("negotiable instruments act", "ni"),
    ("n.i. act", "ni"),
    ("n. i. act", "ni"),
    ("n.i.act", "ni"),
    ("ni act", "ni"),
    ("indian penal code", "ipc"),
    ("penal code", "ipc"),
    ("i.p.c.", "ipc"),
    ("i.p.c", "ipc"),
    ("i. p. c.", "ipc"),
    ("code of criminal procedure", "crpc"),
    ("criminal procedure code", "crpc"),
    ("cr.p.c.", "crpc"),
    ("cr.p.c", "crpc"),
    ("cr. p. c.", "crpc"),
    ("c.r.p.c.", "crpc"),
    ("c.r.p.c", "crpc"),
    ("crpc", "crpc"),
    ("code of civil procedure", "cpc"),
    ("civil procedure code", "cpc"),
    ("c.p.c.", "cpc"),
    ("c.p.c", "cpc"),
    ("c. p. c.", "cpc"),
    ("cpc", "cpc"),
    ("dowry prohibition act", "dpa"),
    ("d.p. act", "dpa"),
    ("dp act", "dpa"),
    ("indian evidence act", "iea"),
    ("evidence act", "iea"),
    ("i.e.a.", "iea"),
    ("i.e.a", "iea"),
    ("constitution of india", "constitution"),
    ("constitution", "constitution"),
    ("central motor vehicles rules", "cmvr"),
    ("motor vehicles act", "mva"),
    ("m.v. act", "mva"),
    ("m.v.a.", "mva"),
    ("mv act", "mva"),
    ("specific relief act", "sra"),
    ("s.r.a.", "sra"),
    ("transfer of property act", "tpa"),
    ("t.p. act", "tpa"),
    ("t.p.a.", "tpa"),
    ("tp act", "tpa"),
    ("limitation act", "lima"),
    ("indian contract act", "ica"),
    ("contract act", "ica"),
    ("i.c.a.", "ica"),
    ("registration act", "rega"),
    ("hindu marriage act", "hma"),
    ("h.m.a.", "hma"),
    ("hindu succession act", "hsa"),
    ("h.s.a.", "hsa"),
    ("hindu adoptions and maintenance act", "hama"),
    ("guardians and wards act", "gwa"),
    ("special marriage act", "sma"),
    ("arbitration and conciliation act", "aca"),
    ("arbitration act", "aca"),
    ("indian stamp act", "isa"),
    ("stamp act", "isa"),
    ("income-tax act", "ita"),
    ("income tax act", "ita"),
    ("i.t. act", "ita"),
    ("it act", "ita"),
    ("companies act", "comp"),
    ("prevention of corruption act", "pca"),
    ("p.c. act", "pca"),
    ("pc act", "pca"),
    ("protection of children from sexual offences act", "pocso"),
    ("pocso act", "pocso"),
    ("pocso", "pocso"),
    ("prevention of money-laundering act", "pmla"),
    ("prevention of money laundering act", "pmla"),
    ("pmla", "pmla"),
    ("sarfaesi act", "sarfaesi"),
    ("sarfaesi", "sarfaesi"),
    ("right to information act", "rti"),
    ("r.t.i. act", "rti"),
    ("rti act", "rti"),
    ("rti", "rti"),
    ("maharashtra co-operative societies act", "mcs"),
    ("maharashtra cooperative societies act", "mcs"),
    ("co-operative societies act", "mcs"),
    ("m.c.s. act", "mcs"),
    ("mcs act", "mcs"),
    ("maharashtra rent control act", "mrca"),
    ("maharashtra land revenue code", "mlrc"),
    ("delhi rent control act", "drca"),
    ("indian partnership act", "ipa"),
    ("partnership act", "ipa"),
    ("insolvency and bankruptcy code", "ibc"),
    ("i.b.c.", "ibc"),
    ("ibc", "ibc"),
    ("information technology act", "itact"),
    ("consumer protection act", "cpa"),
    ("c.p. act", "cpa"),
    ("industrial disputes act", "ida"),
    ("domestic violence act", "dvact"),
    ("d.v. act", "dvact"),
    ("protection of women from domestic violence act", "pwdva"),
    ("scheduled castes and the scheduled tribes", "scst"),
    ("arms act", "arms"),
    ("ndps act", "ndps"),
    ("narcotic drugs and psychotropic substances act", "ndps"),
    ("real estate (regulation and development) act", "rera"),
    ("rera", "rera"),
    ("commercial courts act", "cca"),
    ("court fees act", "cfa"),
    ("court-fees act", "cfa"),
    ("suits valuation act", "sva"),
    ("general clauses act", "gca"),
    ("contempt of courts act", "conca"),
    ("criminal procedure (identification) act", "cpia"),
    ("legal services authorities act", "lsa"),
    ("electricity act", "ea"),
    ("customs act", "cust"),
    ("cgst act", "cgst"),
    ("igst act", "igst"),
    ("gst act", "gst"),
    ("banking regulation act", "bra"),
    ("sebi act", "sebi"),
    ("fema", "fema"),
    ("essential commodities act", "eca"),
    ("copyright act", "copya"),
    ("trade marks act", "tma"),
    ("patents act", "pata"),
    ("b.n.s.s.", "bnss"),
    ("b.n.s.s", "bnss"),
    ("b.n.s.", "bns"),
    ("b.n.s", "bns"),
    ("b.s.a.", "bsa"),
    ("b.s.a", "bsa"),
    ("prmla", "prmla"),
    ("bnss", "bnss"),
    ("bns", "bns"),
    ("bsa", "bsa"),
    ("ipc", "ipc"),
    ("iea", "iea"),
    ("dpa", "dpa"),
    ("mva", "mva"),
    ("sra", "sra"),
    ("tpa", "tpa"),
    ("ica", "ica"),
    ("hma", "hma"),
    ("hsa", "hsa"),
    ("aca", "aca"),
    ("isa", "isa"),
    ("cmvr", "cmvr"),
    ("lima", "lima"),
    ("rega", "rega"),
    # Devanagari (Hindi & Marathi) statute names & abbreviations
    ("भारतीय नागरिक सुरक्षा संहिता", "bnss"),
    ("भारतीय न्याय संहिता", "bns"),
    ("भारतीय साक्ष्य अधिनियम", "bsa"),
    ("भारतीय दंड संहिता", "ipc"),
    ("भा.दं.सं.", "ipc"),
    ("भा.दं.सं", "ipc"),
    ("भा.द.वि.", "ipc"),
    ("भादंवि", "ipc"),
    ("दंड प्रक्रिया संहिता", "crpc"),
    ("दं.प्र.सं.", "crpc"),
    ("दं.प्र.सं", "crpc"),
    ("फौजदारी प्रक्रिया संहिता", "crpc"),
    ("सिविल प्रक्रिया संहिता", "cpc"),
    ("दीवानी प्रक्रिया संहिता", "cpc"),
    ("दिवाणी प्रक्रिया संहिता", "cpc"),
    ("परक्राम्य लिखत अधिनियम", "ni"),
    ("चलाऊ दस्तऐवज अधिनियम", "ni"),
    ("भारतीय साक्ष्य कायदा", "iea"),
    ("भारतीय संविधान", "constitution"),
    ("भारत का संविधान", "constitution"),
    ("मोटार वाहन कायदा", "mva"),
    ("मोटर वाहन अधिनियम", "mva"),
    ("माहितीचा अधिकार अधिनियम", "rti"),
    ("सूचना का अधिकार अधिनियम", "rti"),
]

_CANONICAL_ACT_DISPLAY: Dict[str, str] = {
    "bnss": "BNSS", "bns": "BNS", "bsa": "BSA", "ipc": "IPC", "crpc": "CRPC",
    "cpc": "CPC", "ni": "NI ACT", "dpa": "DPA", "iea": "IEA",
    "constitution": "CONSTITUTION", "cmvr": "CMVR", "mva": "MVA", "sra": "SRA",
    "tpa": "TPA", "lima": "LIMITATION", "ica": "ICA", "rega": "REGISTRATION",
    "hma": "HMA", "hsa": "HSA", "hama": "HAMA", "gwa": "GWA", "sma": "SMA",
    "aca": "ACA", "isa": "STAMP ACT", "prmla": "PRMLA",
    "ita": "INCOME TAX ACT", "comp": "COMPANIES ACT", "pca": "PC ACT",
    "pocso": "POCSO", "pmla": "PMLA", "sarfaesi": "SARFAESI", "rti": "RTI ACT",
    "mcs": "MCS ACT", "mrca": "MRCA", "mlrc": "MLRC", "drca": "DRCA",
    "ipa": "PARTNERSHIP ACT", "ibc": "IBC", "itact": "IT ACT",
    "cpa": "CPA", "ida": "ID ACT", "dvact": "DV ACT", "pwdva": "PWDVA",
    "scst": "SCST ACT", "arms": "ARMS ACT", "ndps": "NDPS ACT", "rera": "RERA",
    "cca": "COMMERCIAL COURTS ACT", "cfa": "COURT FEES ACT", "sva": "SUITS VALUATION ACT",
    "gca": "GENERAL CLAUSES ACT", "conca": "CONTEMPT OF COURTS ACT",
    "cpia": "CRIMINAL PROCEDURE (IDENTIFICATION) ACT", "lsa": "LSA",
    "ea": "ELECTRICITY ACT", "cust": "CUSTOMS ACT", "cgst": "CGST ACT", "igst": "IGST ACT",
    "gst": "GST ACT", "bra": "BANKING REGULATION ACT", "sebi": "SEBI ACT", "fema": "FEMA",
    "eca": "EC ACT", "copya": "COPYRIGHT ACT", "tma": "TRADE MARKS ACT", "pata": "PATENTS ACT",
}

_ACT_KEYS = set(_CANONICAL_ACT_DISPLAY.keys())
_REPORTER_RE = re.compile(r"\b(scc|air|insc|scr|supp|scale|online|crlj)\b", re.I)

_MONTH_NAMES_RE = "|".join(sorted(MONTH_MAP.keys(), key=len, reverse=True))
_DAYS_IN_MONTH = {1: 31, 2: 29, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}

# Devanagari -> Latin phonetic transliteration (Hunterian-style for Indian legal names)
_DEV_CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z", "ड़": "d", "ढ़": "dh", "फ़": "f",
}
_DEV_INDEP_VOW = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
_DEV_MATRA = {
    "ा": "a", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "n", "ँ": "n", "ः": "h",
}

_PARTY_TITLES = {
    "shri", "smt", "sri", "sh", "mr", "mrs", "ms", "miss", "mst", "dr", "prof", "late",
    "m/s", "ms.", "messrs", "adv", "advocate", "justice", "hon'ble", "honble", "ld", "learned",
    "kum", "kumari", "ku", "er", "ca",
    "श्री", "श्रीमती", "डॉ", "स्व", "कु", "सर्वश्री", "मे",
}
_STOP_PARTY_WORDS = {
    "the", "of", "and", "or", "in", "on", "at", "by", "for", "with", "from",
    "versus", "vs", "v", "v.", "resident", "residing", "proprietor", "director",
    "appellant", "respondent", "petitioner", "complainant", "accused", "plaintiff", "defendant",
}


@dataclass(frozen=True)
class Mention:
    kind: str         # "event", "deadline", "amount", "number", "law"
    in_draft: str     # verbatim substring in source text
    normalised: str   # normalised canonical string
    start: int
    end: int
    meta: Tuple[Tuple[str, str], ...] = ()


def flat_text(s: Optional[str]) -> str:
    s = unicodedata.normalize("NFC", s or "").translate(_PUNCT).translate(_DEV_DIGITS)
    return re.sub(r"\s+", " ", s).strip().lower()


def squash_text(s: Optional[str]) -> str:
    return flat_text(s).replace(" ", "")


def devanagari_digits(s: str) -> str:
    return unicodedata.normalize("NFC", s or "").translate(_PUNCT).translate(_DEV_DIGITS)


def transliterate_devanagari(text: str) -> str:
    """Convert Devanagari words into ASCII Latin phonetic lowercase form."""
    s = unicodedata.normalize("NFC", text or "").translate(_DEV_DIGITS)
    out: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        # handle nukta two-char clusters
        if i + 1 < n and s[i + 1] == "\u093c":
            cluster = s[i : i + 2]
            if cluster in _DEV_CONS:
                ch = cluster
                step = 2
            else:
                step = 1
        else:
            step = 1

        if ch in _DEV_CONS:
            out.append(_DEV_CONS[ch])
            nxt = s[i + step] if i + step < n else ""
            if nxt == "्":  # virama suppresses inherent 'a'
                step += 1
            elif nxt in _DEV_MATRA:
                out.append(_DEV_MATRA[nxt])
                step += 1
            else:
                # inherent 'a' unless word-final consonant
                is_end = (i + step >= n) or not ("\u0900" <= nxt <= "\u097f")
                if not is_end:
                    out.append("a")
            i += step
        elif ch in _DEV_INDEP_VOW:
            out.append(_DEV_INDEP_VOW[ch])
            i += 1
        elif ch in _DEV_MATRA:
            out.append(_DEV_MATRA[ch])
            i += 1
        elif ch == "्":
            i += 1
        else:
            out.append(ch.lower())
            i += 1
    res = "".join(out)
    # Normalise common transliteration variants (`ee`/`i`, `oo`/`u`, `aa`/`a`, `sh`/`s`)
    res = re.sub(r"ee", "i", res)
    res = re.sub(r"oo", "u", res)
    res = re.sub(r"aa", "a", res)
    return res


def phonetic_name_key(token: str) -> str:
    """Reduce a name token into consonant-leaning phonetic skeleton for Dev <-> Latin matching."""
    t = transliterate_devanagari(token)
    t = re.sub(r"[^a-z]", "", t)
    if not t:
        return ""
    t = t.replace("w", "v").replace("ph", "f")
    t = re.sub(r"(.)\1+", r"\1", t)
    return t


def cross_script_phonetic_key(token: str) -> str:
    """Schwa-tolerant phonetic skeleton for matching Devanagari <-> Latin Indian names (e.g. देशमुख <-> Deshmukh)."""
    k = phonetic_name_key(token)
    if len(k) <= 2:
        return k
    # Normalise nasal assimilation before labials (Shambhu/Smbhu), gn/gy/ny/dny clusters, and drop medial schwa 'a'
    head = k[0]
    tail = k[1:].replace("sh", "s").replace("mp", "np").replace("mb", "nb").replace("a", "")
    tail = re.sub(r"(.)\1+", r"\1", tail)
    return head + tail


def parse_indian_number_words(phrase: str) -> Optional[float]:
    """Parse English or Hindi number-word expressions (e.g. 'Seven Lakh Forty Thousand', 'दो लाख')."""
    raw = devanagari_digits(phrase).lower()
    raw = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", raw)
    raw = re.sub(r"[,/-]+", " ", raw)
    tokens = [w for w in raw.split() if w not in {"rupees", "rs", "inr", "only", "रुपये", "रुपए", "मात्र", "के", "करीब", "and", "a"}]
    if not tokens:
        return None
    # Detect mixed digits + scale: "7.40 lakh", "1 lakh", "10.875 lakh"
    if len(tokens) == 2 and re.fullmatch(r"\d+(?:\.\d+)?", tokens[0]):
        num = float(tokens[0])
        sc = _ENG_SCALES.get(tokens[1]) or _HI_SCALES.get(tokens[1])
        if sc:
            return num * sc

    total = 0.0
    current = 0.0
    add_frac_next = 0.0
    matched_any = False
    for idx_t, tok in enumerate(tokens):
        if tok in ("साढ़े", "साढे"):
            add_frac_next = 0.5
            matched_any = True
            continue
        if tok == "सवा":
            nxt = tokens[idx_t + 1] if idx_t + 1 < len(tokens) else ""
            if nxt in _HI_NUM_WORDS or re.fullmatch(r"\d+(?:\.\d+)?", nxt):
                add_frac_next = 0.25
            else:
                current += 1.25
            matched_any = True
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?", tok):
            current += float(tok) + add_frac_next
            add_frac_next = 0.0
            matched_any = True
        elif tok in _ENG_UNITS:
            current += _ENG_UNITS[tok]
            matched_any = True
        elif tok in _HI_NUM_WORDS:
            current += _HI_NUM_WORDS[tok] + add_frac_next
            add_frac_next = 0.0
            matched_any = True
        elif tok in _HI_FRAC_WORDS:
            current += _HI_FRAC_WORDS[tok]
            add_frac_next = 0.0
            matched_any = True
        elif tok == "half":
            current += 0.5
            matched_any = True
        elif tok == "quarter":
            current += 0.25
            matched_any = True
        elif tok == "hundred" or tok == "सौ":
            current = (current if current else 1) * 100
            matched_any = True
        elif tok in ("thousand", "हजार", "हज़ार"):
            total += (current if current else 1) * 1000
            current = 0.0
            matched_any = True
        elif tok in ("lakh", "lakhs", "lac", "lacs", "लाख"):
            total += (current if current else 1) * 100000
            current = 0.0
            matched_any = True
        elif tok in ("crore", "crores", "करोड़", "करोड", "कोटी", "कोटि"):
            total += (current if current else 1) * 10000000
            current = 0.0
            matched_any = True
        elif tok in ("million", "millions"):
            total += (current if current else 1) * 1000000
            current = 0.0
            matched_any = True
        else:
            return None
    return float(total + current) if matched_any else None


def _roman_to_int(r: str) -> int:
    vals = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500}
    total = 0
    rl = r.lower()
    for a, b in zip(rl, rl[1:] + " "):
        if a not in vals:
            return 0
        total += -vals[a] if b in vals and vals[b] > vals[a] else vals[a]
    return total


_SORTED_ACT_ALIASES = sorted(ACT_ALIASES, key=lambda kv: -len(kv[0]))
_ACT_ALIAS_MAP = {k: v for k, v in _SORTED_ACT_ALIASES}
_ACT_NAME_ALT = "|".join(re.escape(k) for k, _ in _SORTED_ACT_ALIASES)
_ACT_ALIAS_RE = re.compile(r"(?<![a-z0-9])(" + _ACT_NAME_ALT + r")(?![a-z0-9])")
_YEAR_RE = re.compile(r"\b(18|19|20)\d{2}\b")
_ORDER_KW_RE = re.compile(r"\border\b")
_RULE_KW_RE = re.compile(r"\brule\b")
_ROMAN_ORD_RE = re.compile(r"\bo\s*([ivxlcd]+)\b")
_STOP_LAW_RE = re.compile(r"\b(sections?|secs?|s|u/s|r/w|read|with|of|the|act|articles?|art|clause|sub-section|धारा|कलम)\b\.?")


@functools.lru_cache(maxsize=4096)
def law_canonical_key(s: str) -> str:
    """Canonical law key compatible with trial_kit.text._law while covering broader Indian statutes."""
    raw = flat_text(s)
    if _REPORTER_RE.search(raw):
        return re.sub(r"[^a-z0-9]", "", raw)
    work = _ACT_ALIAS_RE.sub(lambda m: f" {_ACT_ALIAS_MAP[m.group(1)]} ", raw)
    work = _YEAR_RE.sub(" ", work)
    work = _ORDER_KW_RE.sub(" o", work)
    work = _RULE_KW_RE.sub(" r", work)
    work = _ROMAN_ORD_RE.sub(lambda m: " o" + str(_roman_to_int(m.group(1))), work)
    work = _STOP_LAW_RE.sub(" ", work)
    toks = re.findall(r"[a-z0-9()]+", work)
    act = next((t for t in toks if t in _ACT_KEYS), "")
    if not act:
        act = "".join(t for t in toks if not re.match(r"^\d", t))
    rest = "".join(t for t in toks if t != act).replace("(", "").replace(")", "")
    return act + rest


def format_normalised_law(act_key: str, prov: str, unit: str = "section") -> str:
    disp = _CANONICAL_ACT_DISPLAY.get(act_key, act_key.upper())
    p = prov.strip().upper().replace(" ", "")
    if unit == "article":
        return f"{disp} ART {p}"
    if unit == "order":
        return f"{disp} {p}"
    return f"{disp} {p}"


@functools.lru_cache(maxsize=4096)
def number_core_key(s: str) -> str:
    """Normalise numeric identifier keeping leading zeros on fixed tokens and pairing '/' splits cleanly."""
    up = devanagari_digits(s).upper()
    up = re.sub(r"(\d)\s*(?:/|OF|-)\s*(\d)", r"\1/\2", up)
    up = re.sub(r"\bNO\.?\b", " ", up)
    parts = [t.strip("-/") for t in re.findall(r"[A-Z0-9][A-Z0-9/\-]*", up) if re.search(r"\d", t)]
    return " ".join(parts)


def _valid_ymd(y: int, m: int, d: int) -> bool:
    if not (1800 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= _DAYS_IN_MONTH[m]):
        return False
    if m == 2 and d == 29 and not (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)):
        return False
    return True


def _overlaps(span: Tuple[int, int], occupied: List[Tuple[int, int]]) -> bool:
    a, b = span
    return any(not (b <= oa or a >= ob) for oa, ob in occupied)


_CIT_PATTERNS = [
    re.compile(r"(?:\(\d{4}\)|\b\d{4})\s*\(?\d+\)?\s*SCC(?:\s*\([A-Za-z&]+\))?\s*\d+", re.I),
    re.compile(r"\b\d{4}\s+Supp\s*\(\d+\)\s*SCC\s*\d+", re.I),
    re.compile(r"\bAIR\s+\d{4}\s+[A-Z][A-Za-z.&]*\s+\d+", re.I),
    re.compile(r"[\[(]\d{4}[\])]\s*\d+\s*S\.?\s?C\.?\s?R\.?\s*\d+", re.I),
    re.compile(r"\b\d{4}\s*\(\d+\)\s*(?:SCR|SCALE)\s*\d+", re.I),
    re.compile(r"\(\d{4}\)\s*\d+\s*(?:SCALE|DLT|MLJ|KLT|BomCR|CrLJ|Cri\.?\s*LJ)\s*\d+", re.I),
    re.compile(r"\b\d{4}\s+(?:INSC|SCC\s+OnLine\s+[A-Za-z]+|CrLJ|Cri\.?\s*LJ)\s+\d+", re.I),
]
def _parse_word_year(phrase: str) -> Optional[int]:
    """Parse English word-written years like 'nineteen hundred and eighty six' or 'two thousand twenty-four'."""
    p = re.sub(r"[\-,]+", " ", (phrase or "").strip().lower())
    toks = [t for t in p.split() if t != "and"]
    if not toks:
        return None
    if len(toks) == 1 and toks[0].isdigit() and len(toks[0]) in (2, 4):
        yi = int(toks[0])
        return yi if yi >= 100 else (2000 + yi if yi < 50 else 1900 + yi)
    # e.g. "nineteen hundred eighty six" or "nineteen eighty six"
    if toks[0] in ("eighteen", "nineteen") and len(toks) >= 2:
        century = _ENG_UNITS[toks[0]] * 100
        rest = toks[1:]
        if rest and rest[0] == "hundred":
            rest = rest[1:]
        if not rest:
            return century
        val = parse_indian_number_words(" ".join(rest))
        if val is not None and 0 <= int(val) <= 99:
            return century + int(val)
    # e.g. "two thousand twenty four"
    val = parse_indian_number_words(" ".join(toks))
    if val is not None and 1800 <= int(val) <= 2100:
        return int(val)
    return None


_DAY_WORD_ALT = "|".join(sorted(_ENG_DAY_WORDS.keys(), key=len, reverse=True))
_D_WORD_ORD1_RE = re.compile(
    rf"\b({_DAY_WORD_ALT})\s+(?:day\s+of\s+)?(?:(?:the\s+)?month\s+of\s+)?({_MONTH_NAMES_RE})[,.]?\s+"
    rf"((?:19|20)\d{{2}}|(?:nineteen|eighteen|two\s+thousand)(?:\s+(?:hundred|and|[a-z\-]+)){{0,5}})",
    re.I,
)
_D_WORD_ORD2_RE = re.compile(
    rf"\b({_MONTH_NAMES_RE})\s+({_DAY_WORD_ALT})[,.]?\s+((?:19|20)\d{{2}})(?!\d)",
    re.I,
)
_D_ISO_RE = re.compile(r"(?<![\d/-])(?<!\d\.)((?:19|20)\d{2})-(\d{2})-(\d{2})(?![\d/-])(?!\.\d)")
_D_YMD_SLASH_RE = re.compile(r"(?<![\d/-])(?<!\d\.)((?:19|20)\d{2})[./](\d{1,2})[./](\d{1,2})(?![\d/-])(?!\.\d)")
_D_DMY_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*((?:19|20)\d{2}|\d{2})(?!\d)")
_D_WORD1_RE = re.compile(
    rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?[\s./-]*(?:(?:day\s+)?of\s+)?(?:(?:the\s+)?month\s+of\s+)?({_MONTH_NAMES_RE})[,.]?[\s./-]*(?:(?:in\s+)?(?:the\s+)?year\s+|of\s+|,\s*)?((?:19|20)\d{{2}}|\d{{2}})(?!\d)",
    re.I,
)
_D_WORD2_RE = re.compile(
    rf"(?<![A-Za-z])({_MONTH_NAMES_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s*((?:19|20)\d{{2}})(?!\d)",
    re.I,
)
_D_MON_YR_RE = re.compile(
    rf"(?<![A-Za-z\d])({_MONTH_NAMES_RE})[,.]?\s+(?:of\s+)?((?:19|20)\d{{2}})(?!\d)",
    re.I,
)
_PROP_PREF_BEFORE_DATE_RE = re.compile(
    r"(?:h\.?\s*no\.?|house\s*no\.?|premises\s*no\.?|plot\s*no\.?|survey\s*no\.?|flat\s*no\.?|door\s*no\.?|municipal\s*no\.?)\s*:?\s*$",
    re.I,
)
_ORD_RE = re.compile(
    rf"\b(?:Order|O\.?)\s*([IVXLCD]+|\d+)\s*,?\s*(?:Rules?|Rr?\.?)\s*"
    rf"([0-9]+[A-Za-z]?(?:\([0-9A-Za-z\-]+\))*(?:\s*(?:,|&|and)\s*(?:Rules?|Rr?\.?)?\s*[0-9]+[A-Za-z]?(?:\([0-9A-Za-z\-]+\))*)*)"
    rf"(?:\s*(?:,\s*)?(?:of\s+(?:the\s+)?)?({_ACT_NAME_ALT})(?![A-Za-z0-9\u0900-\u097f]))?",
    re.I,
)
_REV_ORD_RE = re.compile(
    rf"\b(?:Rules?|Rr?\.?)\s*([0-9]+[A-Za-z]?(?:\([0-9A-Za-z\-]+\))*(?:\s*(?:,|&|and)\s*(?:Rules?|Rr?\.?)?\s*[0-9]+[A-Za-z]?(?:\([0-9A-Za-z\-]+\))*)*)"
    rf"\s*(?:,\s*)?(?:of\s+)?(?:Order|O\.?)\s*([IVXLCD]+|\d+)"
    rf"(?:\s*(?:,\s*)?(?:of\s+(?:the\s+)?)?({_ACT_NAME_ALT})(?![A-Za-z0-9\u0900-\u097f]))?",
    re.I,
)
_ACT_ORD_RE = re.compile(
    rf"(?<![A-Za-z0-9\u0900-\u097f])({_ACT_NAME_ALT})\s*,?\s*(?:Order|O\.?)\s*([IVXLCD]+|\d+)\s*,?\s*(?:Rules?|Rr?\.?)\s*([0-9]+[A-Za-z]?(?:\([0-9A-Za-z\-]+\))*)",
    re.I,
)
_SEC_RE = re.compile(
    rf"(?:"
    rf"(?:\b(?:Sections?|Secs?|Ss?\.?|u/s(?:ecs?|s)?\.?|under\s+Secs?(?:tions?)?\.?)|धारा|कलम)\s*"
    rf"([0-9]+[A-Za-z\-]*(?:\s*\([0-9A-Za-z\-]+\))*(?:\s*(?:,|/|&|and|read\s+with|r/w|\+)\s*(?:Sections?|Secs?|Ss?\.?)?\s*[0-9]+[A-Za-z\-]*(?:\s*\([0-9A-Za-z\-]+\))*)*)"
    rf"|(?:(?:\b(?:Articles?|Art\.?)|अनुच्छेद)\s*)"
    rf"([0-9]+[A-Za-z\-]*(?:\s*\([0-9A-Za-z\-]+\))*(?:\s*(?:,|/|&|and|read\s+with|r/w|\+)\s*(?:Articles?|Art\.?|अनुच्छेद)?\s*[0-9]+[A-Za-z\-]*(?:\s*\([0-9A-Za-z\-]+\))*)*)"
    rf"|(?:(?:\bRules?|नियम)\s*)"
    rf"([0-9]+[A-Za-z\-]*(?:\s*\([0-9A-Za-z\-]+\))*(?:\s*(?:,|/|&|and|read\s+with|r/w|\+)\s*(?:Rules?|नियम)?\s*[0-9]+[A-Za-z\-]*(?:\s*\([0-9A-Za-z\-]+\))*)*)"
    rf")(?:\s*(?:,\s*)?(?:of\s+(?:the\s+)?|under\s+(?:the\s+)?|in\s+(?:the\s+)?|के|चा|ची|चे)?)?\s*(?<![A-Za-z0-9\u0900-\u097f])({_ACT_NAME_ALT})(?![A-Za-z0-9\u0900-\u097f])(?:\s*,?\s*(?:18|19|20)\d{{2}})?(?:\s+Act)?",
    re.I,
)
_ACT_SEC_RE = re.compile(
    rf"(?<![A-Za-z0-9\u0900-\u097f])({_ACT_NAME_ALT})\s*(?:के\s*|च्या\s*)?(?:,\s*)?(?:(?:(?:Sections?|Secs?|Ss?\.?)|धारा|कलम|अनुच्छेद)\s*)?"
    rf"(?!(?:18|19|20)\d{{2}}\b)"
    rf"([0-9]+[A-Za-z\-]*(?:\s*\([0-9A-Za-z\-]+\))*(?:\s*(?:,|/|&|and|read\s+with|r/w|\+)\s*(?!(?:18|19|20)\d{{2}}\b)[0-9]+[A-Za-z\-]*(?:\s*\([0-9A-Za-z\-]+\))*)*)",
    re.I,
)
_ART_BARE_RE = re.compile(
    r"\b(?:Articles?|Art\.?)\s*"
    r"([0-9]{1,3}[A-Za-z]?(?:\([0-9A-Za-z]+\))*(?:\s*(?:,|/|&|and|read\s+with|r/w)\s*[0-9]{1,3}[A-Za-z]?(?:\([0-9A-Za-z]+\))*)*)"
    r"(?!\s*(?:of\s+(?:the\s+)?|in\s+(?:the\s+)?)?(?:agreement|contract|memorandum|association|deed|bye-?laws?|rules?|charter|treaty|schedule|[A-Z][a-z]+))",
    re.I,
)
_UNK_SEC_RE = re.compile(
    r"\b(?:Sections?|Secs?|S\.?|u/ss?\.?|Rules?)\s*"
    r"([0-9]+[A-Za-z\-]*(?:\([0-9A-Za-z\-]+\))*(?:\s*(?:,|/|&|and|read\s+with|r/w)\s*[0-9]+[A-Za-z\-]*(?:\([0-9A-Za-z\-]+\))*)*)"
    r"\s*(?:,\s*)?(?:of\s+(?:the\s+)?)?([A-Z][A-Za-z0-9&,()\-\s]{2,55}(?:Act|Code|Rules|Regulations|Sanhita|Adhiniyam)(?:\s*,?\s*(?:18|19|20)\d{2})?)",
)
_RATE_RE = re.compile(
    r"(?<!\d)(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)\s*"
    r"(?:(?:simple|compound|penal|contractual|agreed|annual|monthly)\s+){0,2}(?:interest\s+)?"
    r"(?:(?P<monthly>per\s+month\b|p\.?\s*m\b\.?|प्रति\s*माह|मासिक)|per\s+annum\b|p\.?\s*a\b\.?|प्रति\s*वर्ष|वार्षिक)",
    re.I,
)
_INTEREST_BARE_RATE_RE = re.compile(
    r"(?:\b(?P<m1>monthly)\s+interest|(?:annual|simple|compound|penal|contractual)?\s*(?:interest|ब्याज|व्याज))\s*(?:@|at(?:\s+the\s+rate\s+of)?|of|:)?\s*(?<!\d)(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)"
    r"|(?<!\d)(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)\s*(?:(?P<m2>monthly)|annual|simple|compound|penal|contractual)?\s*(?:interest|ब्याज|व्याज)\b",
    re.I,
)
_CURR_DIG_RE = re.compile(
    r"(?<![A-Za-z])(?:(USD|EUR|GBP|SGD|AED|\$)|(?:Rupees|Rs\.?|Re\.?|INR|₹|रु\.?|रू\.?|रुपये|रुपए))"
    r"(?:[ \t]*/?-?[ \t]*(\d[\d,]*(?:\.\d+)?)|[ \t]*\r?\n[ \t]*(\d[\d,]{2,}(?:\.\d+)?))"
    r"[ \t]*(lakhs?|lacs?|crores?|cr\.?|millions?|लाख|करोड़|करोड|कोटी)?(?:/-)?",
    re.I,
)
_SLASH_DASH_AMT_RE = re.compile(r"(?<![\d.,/-])(\d{1,3}(?:,\d{2})*,\d{3}|\d{3,})(?:\.\d{1,2})?\s*/-")
_CURR_HUNDRED_RE = re.compile(
    r"\b(?:Rupees|Rs\.?|INR)\s+([A-Za-z\-]+(?:\s+[A-Za-z\-]+){0,4}\s+hundred(?:\s+(?:and\s+)?[A-Za-z\-]+){0,3})(?:\s+only)?\b"
    r"|\b([A-Za-z\-]+(?:\s+[A-Za-z\-]+){0,3}\s+hundred(?:\s+(?:and\s+)?[A-Za-z\-]+){0,3})\s+(?:rupees|rs\.?)(?:\s+only)?\b",
    re.I,
)
_SCALE_KW_RE = re.compile(r"(?:\b(?:crores?|lakhs?|lacs?|thousand)\b|लाख|करोड़|करोड|हज़ार|हजार)", re.I)
_UNIT_KW_RE = re.compile(r"(?:\b(?:hours?|hrs?|days?|months?|years?|weeks?)\b|घंट[ेों]?|दिन(?:ों)?|माह|महीने?|साल|वर्ष)", re.I)
_WORD_AMT_RE = re.compile(
    r"(?:\b(?:Rupees|Rs\.?|INR)\s+)?((?:(?:[A-Za-z\-]+|\d+(?:\.\d+)?)\s+){0,10}(?:crores?|lakhs?|lacs?|thousand)\b(?:\s+(?:(?:[A-Za-z\-]+|\d+(?:\.\d+)?)\s+){0,9}[A-Za-z\-]+)?(?:\s+only)?)"
    r"|(?:(?:[\u0900-\u097f०-९]+\s+){1,8}(?:लाख|करोड़|करोड|हज़ार|हजार)(?:\s+[\u0900-\u097f]+){0,5}(?:\s*(?:रुपये|रुपए|मात्र))?)",
    re.I,
)
_ENG_TENS_ALT = "twenty|thirty|forty|fourty|fifty|sixty|seventy|eighty|ninety"
_ENG_SMALL_ALT = "one|two|three|four|five|six|seven|eight|nine"
_PER_RE = re.compile(
    r"(?:\b(?:within\s+|period\s+of\s+)?)?"
    r"(\d+|"
    + f"(?:{_ENG_TENS_ALT})[\\s\\-](?:{_ENG_SMALL_ALT})|"
    + "|".join(_ENG_UNITS.keys())
    + r"|दो|तीन|चार|पांच|पाँच|छह|सात|आठ|दस|बारह|चौदह|पंद्रह|पन्द्रह|बीस|इक्कीस|तीस|पैंतालीस|साठ|नब्बे)[\s\-]*"
    r"(?:\([a-zA-Z0-9\s-]+\)[\s\-]*)?(?:(?:working|clear|calendar|business)\s+)?(hours?|hrs?|days?|months?|years?|weeks?|घंट[ेों]?|दिन(?:ों)?|माह|महीने?|महिने|साल|वर्ष|वर्षे)(?![A-Za-z\u0900-\u097f])",
    re.I,
)
_NUM_PREF_RE = re.compile(
    r"(?:\b(?:"
    r"FIR(?:\s+Case)?(?:\s+Crime)?(?:\s+bearing)?(?:\s+No\.?)?|"
    r"Case\s+Crime(?:\s+No\.?)?|Crime(?:\s+No\.?)?|P\.?S\.?\s*Case(?:\s+No\.?)?|"
    r"(?:DD|G\.?D\.?|Diary|Dy\.?|Outward|Inward|Ref\.?|Reference|Memo|Letter|Notice|Order|File|F\.?|Complaint|RTI|CIC|Advt\.?|Advertisement|Notification|Tender|NIT|LOA|Certificate|Cert\.?)(?:\s+No\.?)?|"
    r"(?:Crl\.?\s*|Criminal\s*|Civil\s*|Regular\s*Civil\s*|Regular\s*Criminal\s*|Spl\.?\s*|Special\s*|Commercial\s*)?"
    r"(?:Appeal|Complaint|Case|Ct\.?\s*Cases?|Misc\.?\s*Writ\s*Petition|Writ\s*Petition|Petition|Application|Revision|Review|Suit|Arbitration\s*Case|Mediation\s*Application|"
    r"W\.?P\.?A\.?|W\.?P\.?(?:\s*\([A-Za-z.]+\))?|C\.?W\.?P\.?|SLP(?:\s*\([A-Za-z.]+\))?|L\.?P\.?A\.?|T\.?P\.?|"
    r"F\.?A\.?O\.?|R\.?F\.?A\.?|R\.?C\.?S\.?|R\.?C\.?C\.?|O\.?S\.?|C\.?S\.?|R\.?S\.?A\.?|S\.?A\.?|F\.?A\.?|C\.?A\.?|E\.?P\.?|"
    r"C\.?C\.?|S\.?T\.?|S\.?C\.?|C\.?R\.?|G\.?R\.?|Sessions\s*Trial|I\.?A\.?|M\.?A\.?|C\.?M\.?|CRMA|M\.?Cr\.?C\.?|Crl\.?\s*M\.?[CA]\.?|"
    r"M\.?C\.?|M\.?A\.?C\.?P\.?|M\.?A\.?C\.?T\.?|MAC\s*Case|O\.?A\.?|T\.?A\.?|C\.?P\.?|Arb\.?\s*P\.?|A\.?C\.?|O\.?M\.?P\.?)(?:\s*No\.?)?|"
    r"Cheque(?:\s+bearing)?(?:\s+(?:No\.?|number))?|"
    r"Demand\s+Draft(?:\s+No\.?)?|Account(?:\s+bearing)?(?:\s+(?:No\.?|number))?|A/c(?:\s+(?:No\.?|number))?|"
    r"(?:Performance\s+)?Bank\s+Guarantee(?:\s+No\.?)?|PBG(?:\s+No\.?)?|B\.?G\.?(?:\s+No\.?)?|"
    r"UTR(?:\s+No\.?)?|NEFT(?:\s+No\.?)?|RTGS(?:\s+No\.?)?|Challan(?:\s+No\.?)?|Invoice(?:\s+No\.?)?|"
    r"CNR(?:\s+No\.?)?|Vehicle(?:\s+bearing)?(?:\s+(?:registration|regd?\.?))?(?:\s+(?:No\.?|number))?|"
    r"Survey(?:\s+No\.?)?|Sy\.?\s*No\.?|Gat(?:\s+No\.?)?|Gut(?:\s+No\.?)?|C\.?T\.?S\.?(?:\s+No\.?)?|Patta(?:\s+No\.?)?|Mutation\s+Entry(?:\s+No\.?)?|M\.?E\.?\s*No\.?|"
    r"Plot(?:\s+No\.?)?|Flat(?:\s+No\.?)?|Shop(?:\s+No\.?)?|Room(?:\s+No\.?)?|Premises(?:\s+No\.?)?|H\.?\s*No\.?|House(?:\s+No\.?)?|"
    r"Khata(?:\s+No\.?)?|Khasra(?:\s+No\.?)?|Book(?:\s+No\.?)?|Vol\.?(?:\s+No\.?)?|"
    r"(?:Sale\s+)?Deed(?:\s+No\.?)?|Doc(?:ument)?\.?(?:\s+No\.?)?|Reg(?:istration|n|d)?\.?(?:\s+No\.?)?|"
    r"Policy(?:\s+bearing)?(?:\s+(?:No\.?|number))?|Licen[cs]e(?:\s+No\.?)?|"
    r"Loan(?:\s*(?:ID|No\.?|Account(?:\s*No\.?)?))?|"
    r"(?:MLC|PMR|FSL|RFSL|MR|Muddemal)(?:\s+No\.?)?|"
    r"(?:Speed\s+Post|Consignment|Tracking|Article)(?:\s+No\.?)?|"
    r"Serial\s+No\.?|"
    r"(?:IPD\s*|Final\s*)?(?:Receipt|Bill)(?:\s+No\.?)?|Mobile(?:\s+No\.?)?|Aadhaar(?:\s+No\.?)?|Aadhar(?:\s+No\.?)?|PAN|GSTIN|CIN|DIN|UIN|UDIN|PRN|TAN|IFSC|Chassis(?:\s+No\.?)?|Engine(?:\s+No\.?)?|"
    r"(?:Exh?|Ext|Ex)\s*\.?\s*(?:No\.?)?"
    r")|(?:प्राथमिकी|एफआईआर|अपराध|वाद|चेक|खाता|वाहन|खसरा|गट|सर्वे|नोंदणी)\s*(?:संख्या|क्र\.?|नं\.?)?)\s*:?\s*"
    r"([A-Z]{2}[\s\-]?\d{1,2}[\s\-]?[A-Z]{1,3}[\s\-]?\d{3,4}|"
    r"[A-Z0-9]+(?:\s*(?:/|of|-)\s*[A-Z0-9]+)+|"
    r"[A-Z]{5}\d{4}[A-Z]|"
    r"[A-Z]{1,4}\d{5,14}|"
    r"[A-Z]{1,3}-?\d{1,6}|"
    r"\d{3,6}(?:\s+\d{3,6}){1,3}|"
    r"\d{1,28})\b",
    re.I,
)
_BARE_ID_RE = re.compile(
    r"(?<![\d./-])(?:"
    r"(?:[A-Z0-9]{1,8}(?:/[A-Z0-9\-]{1,16}){2,6})|"
    r"(?:No\.?\s+)?[1-9]\d{0,6}(?:\s*/\s*|\s+of\s+)(?:19|20)\d{2}|"
    r"(?:\d{1,5}-\d{1,5}-\d{1,5})|"
    r"(?:[A-Z]{5}\d{4}[A-Z])|"
    r"(?:[A-Z]{1,5}\d{0,3}/[A-Z0-9\-]+)|"
    r"(?:[A-Z]{2}\d{1,2}[A-Z]{1,3}\d{3,4})|"
    r"(?:[A-Z]{1,3}\d{6,14})|"
    r"(?:\d{8,28})"
    r")(?!\d)",
    re.I,
)


def extract_mentions(text: str) -> List[Mention]:
    """Extract all verifiable date, deadline, amount, law, and identifier mentions with exact spans."""
    if not text:
        return []
    # Keep original length index alignment: transliterate only Devanagari digits (1-to-1 length!).
    src_ascii_digits = text.translate(_PUNCT).translate(_DEV_DIGITS)
    occupied: List[Tuple[int, int]] = []
    out: List[Mention] = []

    def _add(m: Mention) -> None:
        occupied.append((m.start, m.end))
        out.append(m)

    # 1. Reported Law Citations FIRST (before dates/numbers inside citations get misparsed!)
    for pat in _CIT_PATTERNS:
        for m in pat.finditer(src_ascii_digits):
            sp = m.span()
            if not _overlaps(sp, occupied):
                raw = text[sp[0]:sp[1]]
                _add(Mention("law", raw, re.sub(r"\s+", " ", raw.strip()), sp[0], sp[1], (("subtype", "citation"),)))

    # 2. Numeric & Written Dates
    d_iso, d_dmy, d_word1, d_word2, d_mon_yr = _D_ISO_RE, _D_DMY_RE, _D_WORD1_RE, _D_WORD2_RE, _D_MON_YR_RE

    for m in d_iso.finditer(src_ascii_digits):
        sp = m.span()
        y, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not _overlaps(sp, occupied) and _valid_ymd(y, mo, dy):
            _add(Mention("event", text[sp[0]:sp[1]], f"{y:04d}-{mo:02d}-{dy:02d}", sp[0], sp[1]))

    for m in _D_YMD_SLASH_RE.finditer(src_ascii_digits):
        sp = m.span()
        y, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not _overlaps(sp, occupied) and _valid_ymd(y, mo, dy):
            _add(Mention("event", text[sp[0]:sp[1]], f"{y:04d}-{mo:02d}-{dy:02d}", sp[0], sp[1]))

    for m in d_dmy.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        # Do not misparse hyphenated property numbers ("House No. 10-2-25", "Survey No. 4-5-20") as dates!
        if "-" in m.group(0) and _PROP_PREF_BEFORE_DATE_RE.search(src_ascii_digits[max(0, sp[0] - 25) : sp[0]]):
            continue
        d_raw, mo_raw, y_raw = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y_raw if y_raw >= 100 else (2000 + y_raw if y_raw < 50 else 1900 + y_raw)
        if _valid_ymd(y, mo_raw, d_raw):
            _add(Mention("event", text[sp[0]:sp[1]], f"{y:04d}-{mo_raw:02d}-{d_raw:02d}", sp[0], sp[1]))
        elif _valid_ymd(y, d_raw, mo_raw):  # e.g. US numeric string 12/25/2024
            _add(Mention("event", text[sp[0]:sp[1]], f"{y:04d}-{d_raw:02d}-{mo_raw:02d}", sp[0], sp[1]))

    for m in d_word1.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        dy, mn, y_raw = int(m.group(1)), MONTH_MAP.get(m.group(2).lower(), 0), int(m.group(3))
        y = y_raw if y_raw >= 100 else (2000 + y_raw if y_raw < 50 else 1900 + y_raw)
        if _valid_ymd(y, mn, dy):
            _add(Mention("event", text[sp[0]:sp[1]], f"{y:04d}-{mn:02d}-{dy:02d}", sp[0], sp[1]))

    for m in d_word2.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        mn, dy, y = MONTH_MAP.get(m.group(1).lower(), 0), int(m.group(2)), int(m.group(3))
        if _valid_ymd(y, mn, dy):
            _add(Mention("event", text[sp[0]:sp[1]], f"{y:04d}-{mn:02d}-{dy:02d}", sp[0], sp[1]))

    for m in _D_WORD_ORD1_RE.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        dw_key = re.sub(r"\s+", " ", m.group(1).lower().strip())
        dy = _ENG_DAY_WORDS.get(dw_key, 0)
        mn = MONTH_MAP.get(m.group(2).lower(), 0)
        yr_parsed = _parse_word_year(m.group(3))
        if yr_parsed and _valid_ymd(yr_parsed, mn, dy):
            _add(Mention("event", text[sp[0]:sp[1]], f"{yr_parsed:04d}-{mn:02d}-{dy:02d}", sp[0], sp[1]))

    for m in _D_WORD_ORD2_RE.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        mn = MONTH_MAP.get(m.group(1).lower(), 0)
        dw_key = re.sub(r"\s+", " ", m.group(2).lower().strip())
        dy = _ENG_DAY_WORDS.get(dw_key, 0)
        y = int(m.group(3))
        if _valid_ymd(y, mn, dy):
            _add(Mention("event", text[sp[0]:sp[1]], f"{y:04d}-{mn:02d}-{dy:02d}", sp[0], sp[1]))

    for m in d_mon_yr.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        mn, y = MONTH_MAP.get(m.group(1).lower(), 0), int(m.group(2))
        if 1 <= mn <= 12:
            _add(Mention("event", text[sp[0]:sp[1]], f"{y:04d}-{mn:02d}", sp[0], sp[1]))

    # 3. Statutory Provisions & Multi-Section Expressions
    # Run Order+Rule (Act-last) and Section/Article+Act BEFORE Act-first Order+Rule so 'Section 482 Cr. P. C., Order VII Rule 11(d), CPC' parses cleanly!
    ord_re = _ORD_RE
    for m in ord_re.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        raw_ord = m.group(1)
        ord_num = int(raw_ord) if raw_ord.isdigit() else _roman_to_int(raw_ord)
        rules_raw = re.findall(r"\d+[A-Za-z]?(?:\([0-9A-Za-z\-]+\))*", m.group(2))
        act_raw = (m.group(3) or "").lower().strip()
        act_short = _ACT_ALIAS_MAP.get(re.sub(r"\s+", " ", act_raw), "cpc") if act_raw else "cpc"
        if ord_num and rules_raw:
            occupied.append(sp)
            for rn in rules_raw:
                out.append(Mention("law", text[sp[0]:sp[1]], format_normalised_law(act_short, f"O{ord_num} R{rn}", "order"), sp[0], sp[1]))

    for m in _REV_ORD_RE.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        rules_raw = re.findall(r"\d+[A-Za-z]?(?:\([0-9A-Za-z\-]+\))*", m.group(1))
        raw_ord = m.group(2)
        ord_num = int(raw_ord) if raw_ord.isdigit() else _roman_to_int(raw_ord)
        act_raw = (m.group(3) or "").lower().strip()
        act_short = _ACT_ALIAS_MAP.get(re.sub(r"\s+", " ", act_raw), "cpc") if act_raw else "cpc"
        if ord_num and rules_raw:
            occupied.append(sp)
            for rn in rules_raw:
                out.append(Mention("law", text[sp[0]:sp[1]], format_normalised_law(act_short, f"O{ord_num} R{rn}", "order"), sp[0], sp[1]))

    # Section / Article / Rule with named Act
    sec_re = _SEC_RE
    for m in sec_re.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        sec_g, art_g, rule_g, act_g = m.group(1), m.group(2), m.group(3), m.group(4)
        unit = "article" if art_g is not None else "section"
        prov_body = sec_g or art_g or rule_g or ""
        act_phrase = re.sub(r"\s+", " ", act_g.lower().strip())
        act_short = _ACT_ALIAS_MAP.get(act_phrase, act_phrase)
        secs = re.findall(r"\d+[A-Za-z]?(?:-[A-Za-z0-9]+)?(?:\s*\([0-9A-Za-z\-]+\))*", prov_body)
        if secs:
            occupied.append(sp)
            for sc in secs:
                sc_clean = re.sub(r"\s+", "", sc).replace("-", "")
                out.append(Mention("law", text[sp[0]:sp[1]], format_normalised_law(act_short, sc_clean, unit), sp[0], sp[1]))

    for m in _ACT_ORD_RE.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        act_short = _ACT_ALIAS_MAP.get(re.sub(r"\s+", " ", m.group(1).lower().strip()), "cpc")
        raw_ord = m.group(2)
        ord_num = int(raw_ord) if raw_ord.isdigit() else _roman_to_int(raw_ord)
        rules_raw = re.findall(r"\d+[A-Za-z]?(?:\([0-9A-Za-z\-]+\))*", m.group(3))
        if ord_num and rules_raw:
            occupied.append(sp)
            for rn in rules_raw:
                out.append(Mention("law", text[sp[0]:sp[1]], format_normalised_law(act_short, f"O{ord_num} R{rn}", "order"), sp[0], sp[1]))

    # Fallback: Section(s) X[, Y] of <Unknown Named> Act[, YYYY]
    unk_sec_re = _UNK_SEC_RE
    for m in unk_sec_re.finditer(src_ascii_digits):
        sp = m.span()
        if not _overlaps(sp, occupied):
            act_nm = re.sub(r"\s*,?\s*(?:18|19|20)\d{2}", "", m.group(2)).strip()
            secs = re.findall(r"\d+[A-Za-z]?(?:-[A-Za-z0-9]+)?(?:\([0-9A-Za-z\-]+\))*", m.group(1))
            if secs:
                occupied.append(sp)
                for sc in secs:
                    out.append(Mention("law", text[sp[0]:sp[1]], f"{act_nm.upper()} {sc.replace('-', '').upper()}", sp[0], sp[1]))

    for m in _ACT_SEC_RE.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        act_phrase = re.sub(r"\s+", " ", m.group(1).lower().strip())
        act_short = _ACT_ALIAS_MAP.get(act_phrase, act_phrase)
        secs = re.findall(r"\d+[A-Za-z]?(?:-[A-Za-z0-9]+)?(?:\s*\([0-9A-Za-z\-]+\))*", m.group(2))
        if secs:
            occupied.append(sp)
            for sc in secs:
                sc_clean = re.sub(r"\s+", "", sc).replace("-", "")
                out.append(Mention("law", text[sp[0]:sp[1]], format_normalised_law(act_short, sc_clean, "section"), sp[0], sp[1]))

    for m in _ART_BARE_RE.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        arts = re.findall(r"[0-9]{1,3}[A-Za-z]?(?:\([0-9A-Za-z]+\))*", m.group(1))
        valid_arts = [a for a in arts if (nm := re.match(r"(\d+)", a)) and int(nm.group(1)) <= 395]
        if valid_arts:
            occupied.append(sp)
            for a in valid_arts:
                out.append(Mention("law", text[sp[0]:sp[1]], format_normalised_law("constitution", a, "article"), sp[0], sp[1]))

    # 4. Rates & Amounts
    rate_re = _RATE_RE
    for m in rate_re.finditer(src_ascii_digits):
        sp = m.span()
        if not _overlaps(sp, occupied):
            num_s = m.group(1)
            unit = "per month" if m.group("monthly") else "per annum"
            _add(Mention("amount", text[sp[0]:sp[1]], f"{num_s}% {unit}", sp[0], sp[1]))

    for m in _INTEREST_BARE_RATE_RE.finditer(src_ascii_digits):
        sp = m.span()
        if not _overlaps(sp, occupied):
            num_s = m.group(2) or m.group(3)
            is_monthly = bool(m.group("m1") or m.group("m2"))
            unit = "per month" if is_monthly else "per annum"
            _add(Mention("amount", text[sp[0]:sp[1]], f"{num_s}% {unit}", sp[0], sp[1]))

    # Currency + digits (+ optional scale) OR currency + Indian words
    curr_dig_re = _CURR_DIG_RE
    for m in curr_dig_re.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        code = (m.group(1) or "").upper()
        if code == "$":
            code = "USD"
        raw_amt_num = m.group(2) or m.group(3)
        try:
            val = float(raw_amt_num.replace(",", ""))
        except (ValueError, AttributeError):
            continue
        sc_word = (m.group(4) or "").lower()
        if sc_word.startswith(("lakh", "lac", "लाख")):
            val *= 100000.0
        elif sc_word.startswith(("crore", "cr", "करो")):
            val *= 10000000.0
        elif sc_word.startswith("million"):
            val *= 1000000.0
        norm_num = str(int(round(val))) if abs(val - round(val)) < 1e-4 else f"{val:.2f}".rstrip("0").rstrip(".")
        norm = f"{code} {norm_num}" if code else norm_num
        _add(Mention("amount", text[sp[0]:sp[1]], norm, sp[0], sp[1]))

    # Standalone Indian '/-' amounts without 'Rs.' prefix (e.g. "7,40,000/-")
    for m in _SLASH_DASH_AMT_RE.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        raw_n = m.group(1).replace(",", "")
        try:
            val = float(raw_n)
        except ValueError:
            continue
        norm_num = str(int(round(val))) if abs(val - round(val)) < 1e-4 else f"{val:.2f}".rstrip("0").rstrip(".")
        _add(Mention("amount", text[sp[0]:sp[1]], norm_num, sp[0], sp[1]))

    # Standalone numeric + scale / amount words: anchor FIRST on scale keyword then scan local window!
    for km in _SCALE_KW_RE.finditer(src_ascii_digits):
        w_start = max(0, km.start() - 105)
        w_end = min(len(src_ascii_digits), km.end() + 75)
        for m in _WORD_AMT_RE.finditer(src_ascii_digits[w_start:w_end]):
            sp = (w_start + m.start(), w_start + m.end())
            if _overlaps(sp, occupied):
                continue
            raw_sub = text[sp[0]:sp[1]].strip()
            val = parse_indian_number_words(raw_sub)
            if val is None and " " in raw_sub:
                words_tok = [(wm.start(), wm.end(), wm.group(0)) for wm in re.finditer(r"\S+", raw_sub)]
                while len(words_tok) >= 2:
                    words_tok.pop()
                    cand_sub = raw_sub[: words_tok[-1][1]].strip()
                    val = parse_indian_number_words(cand_sub)
                    if val is not None:
                        sp = (sp[0], sp[0] + len(cand_sub))
                        raw_sub = cand_sub
                        break
            if val is not None and val >= 100:
                norm_num = str(int(round(val))) if abs(val - round(val)) < 1e-4 else f"{val:.2f}".rstrip("0").rstrip(".")
                _add(Mention("amount", raw_sub, norm_num, sp[0], sp[1]))

    # Currency-prefixed word amounts in hundreds (e.g. "Rupees Five Hundred only", "eight hundred rupees")
    for m in _CURR_HUNDRED_RE.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        val = parse_indian_number_words(m.group(1) or m.group(2) or "")
        if val is not None and val >= 100:
            norm_num = str(int(round(val))) if abs(val - round(val)) < 1e-4 else f"{val:.2f}".rstrip("0").rstrip(".")
            _add(Mention("amount", text[sp[0]:sp[1]].strip(), norm_num, sp[0], sp[1]))

    # 5. Period Deadlines: anchor FIRST on time unit keyword then scan all matches in small preceding window!
    for km in _UNIT_KW_RE.finditer(src_ascii_digits):
        w_start = max(0, km.start() - 60)
        w_end = km.end()
        for m in _PER_RE.finditer(src_ascii_digits[w_start:w_end]):
            sp = (w_start + m.start(), w_start + m.end())
            if _overlaps(sp, occupied):
                continue
            cnt_raw = m.group(1).lower()
            if cnt_raw.isdigit():
                cnt = int(cnt_raw)
            elif cnt_raw in _ENG_UNITS:
                cnt = _ENG_UNITS[cnt_raw]
            elif cnt_raw in _HI_NUM_WORDS:
                cnt = _HI_NUM_WORDS[cnt_raw]
            else:
                parsed_cnt = parse_indian_number_words(cnt_raw)
                cnt = int(round(parsed_cnt)) if parsed_cnt is not None else 0
            u_raw = m.group(2).lower()
            if cnt <= 0:
                continue
            if u_raw.startswith(("hour", "hr", "घंट")):
                u = "hour" if cnt == 1 else "hours"
            elif u_raw.startswith(("day", "दिन")):
                u = "day" if cnt == 1 else "days"
            elif u_raw.startswith(("month", "माह", "महीन")):
                u = "month" if cnt == 1 else "months"
            elif u_raw.startswith(("year", "साल", "वर्ष")):
                u = "year" if cnt == 1 else "years"
            else:
                u = "week" if cnt == 1 else "weeks"
            _add(Mention("deadline", text[sp[0]:sp[1]], f"{cnt} {u}", sp[0], sp[1], (("subtype", "period"),)))

    # 6. Structured Numbers & Legal Identifiers
    num_pref_re = _NUM_PREF_RE
    for m in num_pref_re.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        raw = text[sp[0]:sp[1]].strip()
        # Guard against "suit: 2014" / "order: 2023" bare-year prose false positives
        if ":" in raw and not re.search(r"\b(?:no\.?|number|#|id)\b", raw, re.I) and re.fullmatch(r"(?:19|20)\d{2}", m.group(1).strip()):
            continue
        core = number_core_key(raw)
        if core:
            _add(Mention("number", raw, core, sp[0], sp[1]))

    # Bare slash/code identifiers
    bare_id_re = _BARE_ID_RE
    for m in bare_id_re.finditer(src_ascii_digits):
        sp = m.span()
        if _overlaps(sp, occupied):
            continue
        raw = text[sp[0]:sp[1]].strip()
        core = number_core_key(raw)
        if core:
            _add(Mention("number", raw, core, sp[0], sp[1]))

    out.sort(key=lambda x: x.start)
    return out


def split_lines_with_spans(text: str) -> List[Tuple[int, int, str]]:
    """Split text into lines tracking [start, end) character offsets."""
    lines: List[Tuple[int, int, str]] = []
    pos = 0
    for raw_ln in (text or "").splitlines(keepends=True):
        stripped = raw_ln.rstrip("\r\n")
        lines.append((pos, pos + len(stripped), stripped))
        pos += len(raw_ln)
    if text and not text.endswith(("\n", "\r")) and not lines:
        lines.append((0, len(text), text))
    return lines


def context_tokens(s: str) -> set[str]:
    w = flat_text(s)
    toks = {t for t in re.findall(r"[a-z0-9\u0900-\u097f]{3,}", w)}
    stop = {
        "the", "and", "for", "from", "with", "that", "this", "was", "were", "before", "under", "dated", "order",
        "no", "day", "section", "sections", "article", "articles", "rule", "rules", "clause", "act", "number",
        "date", "amount", "rupees", "rs",
    }
    return toks - stop


def extract_party_tokens(name: str) -> List[str]:
    """Tokenise an Indian legal party name stripping honorifics and corporate noise cleanly."""
    clean = devanagari_digits(name).lower()
    clean = re.sub(r"\bco[\-\s]*operative\b", "cooperative", clean)
    clean = re.sub(r"\(\s*p\s*\)\s*(?=ltd|limited)", " private ", clean)
    clean = re.sub(r"\bm\s*/\s*s\.?\b", " ", clean)
    clean = re.sub(r"\b(?:s|d|w|c|r)\s*/\s*o\.?\b", " ", clean)
    clean = clean.replace(".", " ")
    raw_toks = re.findall(r"[a-z\u0900-\u097f']+", clean)
    toks: List[str] = []
    for t in raw_toks:
        t_strip = t.strip(".'")
        if not t_strip or t_strip in _PARTY_TITLES or t_strip in _STOP_PARTY_WORDS:
            continue
        toks.append(t_strip)
    return toks


def expand_org_abbrevs(tokens: List[str]) -> List[str]:
    rep = {
        "pvt": "private",
        "ltd": "limited",
        "corp": "corporation",
        "co": "company",
        "govt": "government",
        "dept": "department",
        "univ": "university",
        "assn": "association",
        "assoc": "association",
        "soc": "society",
        "coop": "cooperative",
        "dist": "district",
        "hosp": "hospital",
        "inst": "institute",
        "edu": "education",
        "natl": "national",
        "secy": "secretary",
        "commr": "commissioner",
        "engg": "engineering",
    }
    return [rep.get(t, t) for t in tokens]

