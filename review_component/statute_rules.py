"""Verified Indian statutory knowledge base (real Acts & sections only; zero invented laws)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple


@dataclass(frozen=True)
class StatutoryRule:
    domain: str
    trigger: re.Pattern
    act: str
    section: str
    unit: str
    rule_text: str


# Every entry below corresponds to a real, verified Indian statutory provision.
RULES: Tuple[StatutoryRule, ...] = (
    # ── Negotiable Instruments Act (Cheque Bounce) ──
    StatutoryRule(
        domain="cheque_bounce",
        trigger=re.compile(r"\b(?:138\s+(?:NI|Negotiable)|dishonour\s+of\s+cheque|cheque\s+bounce|insufficient\s+funds)\b", re.I),
        act="NI Act",
        section="138",
        unit="section",
        rule_text=(
            "NI Act s.138: Cheque must be presented within validity (3 months); demand notice must be sent within 30 days "
            "of receiving bank return memo info; notice must demand the exact cheque amount and give the drawer 15 days from receipt to pay."
        ),
    ),
    StatutoryRule(
        domain="cheque_bounce",
        trigger=re.compile(r"\b(?:138\s+(?:NI|Negotiable)|142\s+(?:NI|Negotiable)|dishonour\s+of\s+cheque|cheque\s+bounce)\b", re.I),
        act="NI Act",
        section="142",
        unit="section",
        rule_text="NI Act s.142: Complaint must be filed within 1 month of the date on which the cause of action arises (expiry of the 15-day notice period).",
    ),
    # ── Criminal Codes (BNSS / BNS / BSA vs CrPC / IPC / IEA, cutoff 1 July 2024) ──
    StatutoryRule(
        domain="undertrial_bail",
        trigger=re.compile(r"\b(?:436A|479\s+BNSS|undertrial\s+prisoner|maximum\s+period\s+of\s+imprisonment)\b", re.I),
        act="BNSS",
        section="479",
        unit="section",
        rule_text="BNSS s.479 (replaces CrPC s.436A for post-01.07.2024 proceedings): Undertrial release at 1/2 of maximum imprisonment (1/3rd for first-time offender).",
    ),
    StatutoryRule(
        domain="bail",
        trigger=re.compile(r"\b(?:anticipatory\s+bail|438\s+CrPC|482\s+BNSS)\b", re.I),
        act="BNSS",
        section="482",
        unit="section",
        rule_text="BNSS s.482 (replaces CrPC s.438 for proceedings begun on/after 01.07.2024): Anticipatory bail.",
    ),
    StatutoryRule(
        domain="bail",
        trigger=re.compile(r"\b(?:regular\s+bail|bail\s+petition|439\s+CrPC|483\s+BNSS|non-bailable\s+warrant)\b", re.I),
        act="BNSS",
        section="483",
        unit="section",
        rule_text="BNSS s.483 (replaces CrPC s.439 for post-01.07.2024 proceedings): Special powers of High Court/Sessions regarding bail.",
    ),
    StatutoryRule(
        domain="discharge",
        trigger=re.compile(r"\b(?:discharge\s+application|239\s+CrPC|262\s+BNSS|framing\s+of\s+charge)\b", re.I),
        act="BNSS",
        section="262",
        unit="section",
        rule_text="BNSS s.262(1): Discharge application by accused must be preferred within 60 days from the date of supply of copies of documents under s.230 BNSS.",
    ),
    StatutoryRule(
        domain="fir_inquiry",
        trigger=re.compile(r"\b(?:FIR|154\s+CrPC|173\s+BNSS|cognizable\s+offence)\b", re.I),
        act="BNSS",
        section="173",
        unit="section",
        rule_text="BNSS s.173 (replaces CrPC s.154 for post-01.07.2024 offences/FIRs): Information in cognizable cases.",
    ),
    StatutoryRule(
        domain="custodial_death",
        trigger=re.compile(r"\b(?:custodial\s+death|176\s+CrPC|196\s*\(2\)\s*BNSS|magisterial\s+inquiry)\b", re.I),
        act="BNSS",
        section="196",
        unit="section",
        rule_text="BNSS s.196(2) (replaces CrPC s.176(1A) for post-01.07.2024 inquiries): Mandatory Judicial Magistrate inquiry in custodial death/disappearance.",
    ),
    StatutoryRule(
        domain="criminal_offences",
        trigger=re.compile(r"\b(?:120B|criminal\s+conspiracy|61\s+BNS)\b", re.I),
        act="BNS",
        section="61",
        unit="section",
        rule_text="BNS s.61 (replaces IPC s.120B for offences on/after 01.07.2024): Criminal conspiracy.",
    ),
    StatutoryRule(
        domain="criminal_offences",
        trigger=re.compile(r"\b(?:breach\s+of\s+trust|406\s+IPC|409\s+IPC|316\s*\(\d+\)\s*BNS|316\s+BNS)\b", re.I),
        act="BNS",
        section="316",
        unit="section",
        rule_text="BNS s.316 (replaces IPC s.405-409 for offences on/after 01.07.2024): Criminal breach of trust requires entrustment/dominion over property and dishonest misappropriation.",
    ),
    StatutoryRule(
        domain="criminal_offences",
        trigger=re.compile(r"\b(?:cheating|420\s+IPC|318\s*\(\d+\)\s*BNS|318\s+BNS)\b", re.I),
        act="BNS",
        section="318",
        unit="section",
        rule_text="BNS s.318 (replaces IPC s.415-420 for offences on/after 01.07.2024): Cheating requires dishonest/fraudulent inducement at the inception.",
    ),
    StatutoryRule(
        domain="electronic_evidence",
        trigger=re.compile(r"\b(?:65B|63\s+BSA|electronic\s+record)\b", re.I),
        act="BSA",
        section="63",
        unit="section",
        rule_text="BSA s.63 (replaces IEA s.65B for proceedings begun on/after 01.07.2024): Admissibility of electronic records.",
    ),
    # ── POCSO (Mandatory Reporting of Sexual Offences Against Minors) ──
    StatutoryRule(
        domain="pocso",
        trigger=re.compile(r"\b(?:touch(?:ing|ed)|molest|sexual|harass|inappropriate\s+message|secret\s+message|abuse)\b", re.I),
        act="POCSO",
        section="19",
        unit="section",
        rule_text="POCSO Act s.19 & s.21: If a minor (<18) is involved, any person with knowledge/apprehension of a sexual offence has a mandatory duty to report to the Special Juvenile Police Unit or local police (failure punishable under s.21).",
    ),
    # ── Civil Procedure & Limitation ──
    StatutoryRule(
        domain="civil_suit",
        trigger=re.compile(r"\b(?:territorial\s+jurisdiction|section\s+20\s+CPC|plaint|civil\s+suit)\b", re.I),
        act="CPC",
        section="20",
        unit="section",
        rule_text="CPC s.20: Civil suit lies where defendant resides/carries on business or where cause of action wholly/partly arises (NOT plaintiff's residence alone).",
    ),
    StatutoryRule(
        domain="govt_notice",
        trigger=re.compile(r"\b(?:section\s+80\s+CPC|public\s+officer|government\s+notice)\b", re.I),
        act="CPC",
        section="80",
        unit="section",
        rule_text="CPC s.80: Requires 2 months' prior written notice before instituting a suit against the Government or a public officer.",
    ),
    StatutoryRule(
        domain="limitation_decl",
        trigger=re.compile(r"\b(?:declaration|declaratory|article\s+58)\b", re.I),
        act="Limitation Act",
        section="58",
        unit="article",
        rule_text="Limitation Act Art. 58: Suit for any other declaration must be filed within 3 years from when the right to sue first accrues.",
    ),
    StatutoryRule(
        domain="civil_appeal",
        trigger=re.compile(r"\b(?:first\s+appeal|regular\s+appeal|decree\s+dated|article\s+116|original\s+suit|civil\s+judge|copy\s+application)\b", re.I),
        act="Limitation Act",
        section="116",
        unit="article",
        rule_text="Limitation Act Art. 116 & s.12: Civil appeal lies within 90 days to High Court or 30 days to any other court from date of decree/order (excluding time requisite for obtaining certified copy).",
    ),
    # ── Contract, Lease & Registration ──
    StatutoryRule(
        domain="contract",
        trigger=re.compile(r"\b(?:restraint\s+of\s+trade|non-compete|exclusivity|section\s+27)\b", re.I),
        act="Contract Act",
        section="27",
        unit="section",
        rule_text="Contract Act s.27: Post-termination restraints on trade/profession are void (in-term exclusivity is generally valid).",
    ),
    StatutoryRule(
        domain="contract",
        trigger=re.compile(r"\b(?:exclusive\s+jurisdiction|section\s+28|limitation\s+clause|waive\s+right\s+to\s+sue)\b", re.I),
        act="Contract Act",
        section="28",
        unit="section",
        rule_text="Contract Act s.28: Agreements restraining legal proceedings or curtailing statutory limitation periods are void (choosing one competent court among multiple is valid).",
    ),
    StatutoryRule(
        domain="contract",
        trigger=re.compile(r"\b(?:liquidated\s+damages|penalty|forfeit|section\s+74)\b", re.I),
        act="Contract Act",
        section="74",
        unit="section",
        rule_text="Contract Act s.74: On breach, only reasonable compensation not exceeding the named sum/penalty is recoverable.",
    ),
    StatutoryRule(
        domain="lease",
        trigger=re.compile(r"\b(?:lease|rental\s+agreement|leave\s+and\s+licen|tenancy|registration\s+act)\b", re.I),
        act="Registration Act",
        section="17",
        unit="section",
        rule_text="Registration Act s.17(1)(d) & TPA s.107: Leases from year to year or for any term exceeding 1 year require compulsory registration.",
    ),
    # ── Consumer Protection ──
    StatutoryRule(
        domain="consumer",
        trigger=re.compile(r"\b(?:district\s+commission|consumer\s+protection|consumer\s+complaint)\b", re.I),
        act="Consumer Protection Act, 2019",
        section="34",
        unit="section",
        rule_text="CPA 2019 s.34 & s.69: District Commission jurisdiction includes where complainant resides/works (s.34(2)(d)); complaint must be filed within 2 years of cause of action (s.69).",
    ),
    # ── RTI ──
    StatutoryRule(
        domain="rti",
        trigger=re.compile(r"\b(?:right\s+to\s+information|RTI|public\s+information\s+officer|PIO)\b", re.I),
        act="RTI",
        section="6",
        unit="section",
        rule_text="RTI Act s.6(2): Applicant need not give any reason for requesting information; s.6(3): 5-day transfer to another public authority; s.7(1): 30-day disposal (48h for life/liberty).",
    ),
    # ── Family Law (HMA) ──
    StatutoryRule(
        domain="hma",
        trigger=re.compile(r"\b(?:hindu\s+marriage\s+act|divorce|desertion|13\(1\)|section\s+19|void\s+marriage)\b", re.I),
        act="Hindu Marriage Act",
        section="19",
        unit="section",
        rule_text="HMA s.19: Husband cannot sue at his own residence alone (only wife has s.19(iiia)). HMA s.13(1)(ib): Desertion requires continuous 2+ years. HMA s.16: Children of void/voidable marriages are legitimate.",
    ),
    # ── Income Tax ──
    StatutoryRule(
        domain="income_tax",
        trigger=re.compile(r"\b(?:income-tax|CIT\(A\)|270A|249|275|faceless\s+penalty|form\s+35)\b", re.I),
        act="Income-tax Act, 1961",
        section="249",
        unit="section",
        rule_text="Income-tax Act, 1961 s.249(2)/(3): Appeal to CIT(A) within 30 days (condonation for sufficient cause); s.270A(7)/(8): 50% penalty for under-reporting, 200% for misreporting; s.275: penalty limitation.",
    ),
    # ── Arbitration & Conciliation Act, 1996 ──
    StatutoryRule(
        domain="arbitration",
        trigger=re.compile(r"\b(?:arbitrat(?:or|ion)|sole\s+arbitrator|arbitral\s+award)\b", re.I),
        act="Arbitration and Conciliation Act, 1996",
        section="12",
        unit="section",
        rule_text="Arbitration Act s.12(5) & Seventh Schedule: Unilateral appointment of a sole arbitrator by one party / interested person is invalid; s.34(3): set-aside application within 3 months (+30 days max condonable).",
    ),
    # ── RERA ──
    StatutoryRule(
        domain="rera",
        trigger=re.compile(r"\b(?:RERA|real\s+estate\s+regulatory|adjudicating\s+officer|promoter)\b", re.I),
        act="RERA",
        section="71",
        unit="section",
        rule_text="RERA s.71 & s.31/61/63: Compensation claims lie before the Adjudicating Officer (s.71), while promoter contravention penalties (s.61) and non-compliance with orders (s.63) lie before the Authority; s.18 governs refund/interest/compensation.",
    ),
    # ── Companies Act, 2013 ──
    StatutoryRule(
        domain="companies",
        trigger=re.compile(r"\b(?:companies\s+act|NCLT|IEPF|share\s+transfer|transmission\s+of\s+shares|beneficial\s+interest)\b", re.I),
        act="Companies Act, 2013",
        section="58",
        unit="section",
        rule_text="Companies Act s.58: Appeal against refusal of share transfer/transmission within 30/60 days; s.124(6): unclaimed shares transferred to IEPF after 7 years require statutory claim; s.430: civil court barred where NCLT has jurisdiction.",
    ),
    # ── Specific Relief Act, 1963 ──
    StatutoryRule(
        domain="specific_relief",
        trigger=re.compile(r"\b(?:specific\s+relief|declaratory|mandatory\s+injunction|permanent\s+injunction|equally\s+efficacious)\b", re.I),
        act="Specific Relief Act, 1963",
        section="34",
        unit="section",
        rule_text="Specific Relief Act s.34 proviso: Court shall not make a bare declaration where plaintiff can seek further consequential relief and omits to do so; s.41(h): injunction refused when equally efficacious relief exists.",
    ),
    # ── Court Fees & Suits Valuation ──
    StatutoryRule(
        domain="court_fees",
        trigger=re.compile(r"\b(?:court\s+fee|valued\s+for\s+the\s+purposes\s+of\s+court\s+fee|pecuniary\s+jurisdiction|ad\s+valorem)\b", re.I),
        act="Court Fees Act, 1870",
        section="7",
        unit="section",
        rule_text="Court Fees Act s.7(iv)(c) & Suits Valuation Act: Declaration with consequential relief where asset value is ascertainable cannot be arbitrarily undervalued; valuation also determines pecuniary court jurisdiction.",
    ),
    # ── Indian Succession Act, 1925 & Hindu Succession Act, 1956 ──
    StatutoryRule(
        domain="succession",
        trigger=re.compile(r"\b(?:succession\s+certificate|legal\s+heir|coparcener|intestate|hindu\s+succession)\b", re.I),
        act="Indian Succession Act, 1925",
        section="387",
        unit="section",
        rule_text="Indian Succession Act s.387: Succession certificate only authorises collection of debts/securities and does NOT bar a civil suit on title; Hindu Succession Act s.6: daughters are coparceners by birth.",
    ),
    # ── CGST Act, 2017 ──
    StatutoryRule(
        domain="gst",
        trigger=re.compile(r"\b(?:CGST|GST\s+Act|input\s+tax\s+credit|ITC|section\s+73|section\s+74|section\s+107)\b", re.I),
        act="CGST",
        section="107",
        unit="section",
        rule_text="CGST Act s.107(1)/(4): Appeal within 3 months of communication of order (+1 month condonable); s.73 (non-fraud) vs s.74 (fraud/wilful misstatement/suppression) have distinct limitation and penalty rules.",
    ),
    # ── IT Act, 2000 & DPDP Act, 2023 ──
    StatutoryRule(
        domain="cyber_privacy",
        trigger=re.compile(r"\b(?:information\s+technology\s+act|intermediary|data\s+protection|DPDP|personal\s+data)\b", re.I),
        act="Information Technology Act, 2000",
        section="79",
        unit="section",
        rule_text="IT Act s.79: Intermediary safe-harbour requires due diligence & non-initiation/non-modification; s.43/66 cover unauthorised access; DPDP Act 2023 s.6 requires free, specific, informed, unambiguous consent with clear notice.",
    ),
    # ── Labour Codes (Code on Wages, Social Security, OSHWC) ──
    StatutoryRule(
        domain="labour",
        trigger=re.compile(r"\b(?:code\s+on\s+wages|social\s+security|contract\s+labour|provident\s+fund|EPF|ESI|agency\s+workers)\b", re.I),
        act="Code on Wages, 2019",
        section="17",
        unit="section",
        rule_text="Code on Wages s.17: Time limit for payment of wages (7th day of succeeding month for monthly wages; 2 working days on removal/retrenchment), not s.15 (deductions). Also check EPF/ESI thresholds including contract/agency workers.",
    ),
    # ── Stamp Act & Transfer of Property Act Notice ──
    StatutoryRule(
        domain="stamp_tpa",
        trigger=re.compile(r"\b(?:stamp\s+duty|stamp\s+paper|non-judicial\s+stamp|notice\s+to\s+quit|section\s+106)\b", re.I),
        act="Indian Stamp Act, 1899",
        section="35",
        unit="section",
        rule_text="Indian Stamp Act s.35: Unstamped or insufficiently stamped instruments are inadmissible in evidence (subject to impounding and up to 10x penalty); TPA s.106: 15-day notice to quit for monthly leases, 6 months for agricultural/manufacturing.",
    ),
    # ── Maharashtra Co-operative Societies Act, 1960 ──
    StatutoryRule(
        domain="coop_society",
        trigger=re.compile(r"\b(?:co-?operative\s+housing\s+society|managing\s+committee|bye-?laws|deputy\s+registrar)\b", re.I),
        act="Maharashtra Co-operative Societies Act, 1960",
        section="78",
        unit="section",
        rule_text="Maharashtra Co-operative Societies Act s.78 / s.154B: Managing committee removal, AGM disclosure, and society disputes are governed by statutory MCS Act remedies before the Registrar/Co-operative Court.",
    ),
    # ── CPC Orders (Pleadings, Plaint Rejection, Written Statement, Injunctions) ──
    StatutoryRule(
        domain="cpc_pleadings",
        trigger=re.compile(r"\b(?:plaint|written\s+statement|verification|order\s+VI|order\s+VII)\b", re.I),
        act="CPC",
        section="VI",
        unit="order",
        rule_text="CPC Order VI Rule 15: Every pleading must be verified at its foot, distinguishing facts true to knowledge from matters believed true on advice. Order VII Rule 11: Plaint liable to rejection if barred by limitation/law, lacks cause of action, or is undervalued.",
    ),
    StatutoryRule(
        domain="cpc_ws",
        trigger=re.compile(r"\b(?:written\s+statement|para-?wise\s+reply|paragraph\s+by\s+paragraph|order\s+VIII)\b", re.I),
        act="CPC",
        section="VIII",
        unit="order",
        rule_text="CPC Order VIII Rules 3 & 5: Denials in a written statement/reply must be specific, not general; every allegation of fact not denied specifically or by necessary implication is taken to be admitted.",
    ),
    StatutoryRule(
        domain="cpc_injunction",
        trigger=re.compile(r"\b(?:order\s+XXXIX|order\s+39|temporary\s+injunction|ad-?interim\s+injunction)\b", re.I),
        act="CPC",
        section="XXXIX",
        unit="order",
        rule_text="CPC Order XXXIX Rules 1 & 2: Temporary injunction requires prima facie case, balance of convenience, and irreparable injury; ex parte injunctions require reasons and Rule 3 compliance.",
    ),
    # ── Additional BNS / BNSS Core Rules ──
    StatutoryRule(
        domain="forgery",
        trigger=re.compile(r"\b(?:forgery|forged\s+document|463|465|468|471|336\s+BNS|340\s+BNS)\b", re.I),
        act="BNS",
        section="336",
        unit="section",
        rule_text="BNS s.336 & s.340 (replacing IPC s.463-471 for post-01.07.2024 offences): Forgery requires making a 'false document' or electronic record; withholding/concealing a genuine document is not forgery.",
    ),
    StatutoryRule(
        domain="warrant_recall",
        trigger=re.compile(r"\b(?:non-bailable\s+warrant|NBW|70\(2\)|72\(2\)|cancellation\s+of\s+warrant)\b", re.I),
        act="BNSS",
        section="72",
        unit="section",
        rule_text="BNSS s.72(2) (replaces CrPC s.70(2) for post-01.07.2024 proceedings): Every warrant remains in force until cancelled by the Court which issued it or until executed.",
    ),
    StatutoryRule(
        domain="cognizance_bar",
        trigger=re.compile(r"\b(?:195\(1\)|215\s+BNSS|188\s+IPC|public\s+servant.*complaint\s+in\s+writing)\b", re.I),
        act="BNSS",
        section="215",
        unit="section",
        rule_text="BNSS s.215 (replaces CrPC s.195 for post-01.07.2024 proceedings): Bars cognizance of contempt of lawful authority of public servants (e.g. s.188 IPC / s.223 BNS) except on written complaint of the public servant/court.",
    ),
    # ── Constitutional Remedies ──
    StatutoryRule(
        domain="constitution_writs",
        trigger=re.compile(r"\b(?:article\s+32|article\s+226|writ\s+petition|habeas\s+corpus|mandamus|certiorari)\b", re.I),
        act="Constitution",
        section="226",
        unit="article",
        rule_text="Constitution Art. 32 vs Art. 226: Art. 32 lies only before the Supreme Court for Fundamental Rights; Art. 226 lies before High Courts (wider scope, subject to alternative-remedy rule). Art. 12 defines 'State'.",
    ),
    # ── Prevention of Corruption Act ──
    StatutoryRule(
        domain="pca",
        trigger=re.compile(r"\b(?:prevention\s+of\s+corruption|previous\s+sanction|sanction\s+for\s+prosecution|section\s+19\s+PC)\b", re.I),
        act="Prevention of Corruption Act, 1988",
        section="19",
        unit="section",
        rule_text="Prevention of Corruption Act s.19: Previous sanction of the competent authority is mandatory before a court takes cognizance of specified offences against a public servant.",
    ),
    # ── Copyright Act, 1957 ──
    StatutoryRule(
        domain="copyright",
        trigger=re.compile(r"\b(?:copyright|infringement\s+of\s+copyright|fair\s+dealing|section\s+51|section\s+52)\b", re.I),
        act="Copyright Act, 1957",
        section="51",
        unit="section",
        rule_text="Copyright Act s.51 & s.52: Defines infringement vs statutory fair-dealing exceptions (private/personal use, criticism, review, reporting current events).",
    ),
    # ── SEBI Act, 1992 ──
    StatutoryRule(
        domain="sebi",
        trigger=re.compile(r"\b(?:SEBI|Securities\s+Appellate\s+Tribunal|SAT|15T)\b", re.I),
        act="SEBI Act",
        section="15T",
        unit="section",
        rule_text="SEBI Act s.15T: Appeal to Securities Appellate Tribunal (SAT) must be filed within 45 days from receipt of the order (condonable for sufficient cause).",
    ),
    # ── RDDBFI / Debt Recovery ──
    StatutoryRule(
        domain="rddb",
        trigger=re.compile(r"\b(?:DRT|Debt\s+Recovery\s+Tribunal|Recovery\s+of\s+Debts|SARFAESI)\b", re.I),
        act="Recovery of Debts and Bankruptcy Act, 1993",
        section="19",
        unit="section",
        rule_text="RDDBFI Act s.19 & s.18: Banks/FIs recover debts ≥ Rs. 20 lakh before DRT; civil court jurisdiction is barred under s.18.",
    ),
    # ── Industrial Disputes / Retrenchment ──
    StatutoryRule(
        domain="retrenchment",
        trigger=re.compile(r"\b(?:retrenchment|25F|industrial\s+dispute|workman|termination\s+compensation)\b", re.I),
        act="Industrial Disputes Act, 1947",
        section="25F",
        unit="section",
        rule_text="Industrial Disputes Act s.25F (and Industrial Relations Code s.70): Workman with ≥ 1 year continuous service cannot be retrenched without 1 month's notice/pay in lieu, retrenchment compensation (15 days' avg pay per completed year), and notice to Government.",
    ),
    # ── Legal Services Authorities Act ──
    StatutoryRule(
        domain="legal_aid",
        trigger=re.compile(r"\b(?:legal\s+aid|DLSA|SLSA|Legal\s+Services\s+Authorities)\b", re.I),
        act="Legal Services Authorities Act, 1987",
        section="12",
        unit="section",
        rule_text="Legal Services Authorities Act s.12: Entitles women, children, SC/ST, persons in custody, and eligible income groups to free legal services.",
    ),
)


_MINOR_RE = re.compile(r"\b(?:minor|child|girl|boy|trainee|student|14-year|under\s*18)\b", re.I)


def match_applicable_rules(case: Dict[str, Any]) -> List[StatutoryRule]:
    """Return all verified statutory rules triggered by the request/documents."""
    req_text = str((case.get("request") or {}).get("text") or "")
    doc_text = "\n".join((d.get("text") or "") for d in (case.get("documents") or []))
    combined = req_text + "\n" + doc_text
    out = []
    for r in RULES:
        if r.domain == "pocso" and not _MINOR_RE.search(combined):
            continue
        if r.trigger.search(combined):
            out.append(r)
    return out
