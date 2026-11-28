"""Build the contract-renewal test set from CUAD v1 (CC BY 4.0, Hendrycks et al. 2021).

Reference answers are CUAD's expert labels, not written by me. Each prompt holds an
excerpt around the labelled clauses so a run stays cheap. Usage:
  python3 scripts/build_contract_cases.py .cache/cuad/CUAD_v1 [total] [out.csv]
The first 12 cases are always the same; a larger total adds new contracts after them.
"""
import ast
import csv
import random
import re
import sys
from pathlib import Path

CLAUSES = ["Effective Date", "Expiration Date", "Renewal Term",
           "Notice Period To Terminate Renewal", "Governing Law"]
QUESTION = ("Verlängert sich dieser Vertrag automatisch, und wenn ja, um welchen Zeitraum? "
            "Mit welcher Frist muss man kündigen, um die Verlängerung zu verhindern? "
            "Welches Recht gilt?")
# The agent answers in German. A model that translates "California" to "Kalifornien" is
# right, so the keyword accepts both spellings ('|' = either). The first run without this
# failed the stronger model on 3 correct answers and made the fallback look better.
LAW_KEYWORD = {"Republic of Kazakhstan": "Kazakhstan|Kasachstan", "England, United Kingdom": "England",
               "California": "California|Kalifornien", "British Columbia": "British Columbia|Britisch-Kolumbien"}


def parse_list(s):
    try:
        return ast.literal_eval(s)
    except (ValueError, SyntaxError):
        return []


def excerpt(text, clauses, pad=350, max_len=4200):
    spans = []
    for clause in clauses:
        i = text.find(clause[:80])
        if i >= 0:
            spans.append((max(0, i - pad), min(len(text), i + len(clause) + pad)))
    if len(spans) < 3:
        return None
    spans.sort()
    merged = [spans[0]]
    for a, b in spans[1:]:
        if a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    out = " [...] ".join(re.sub(r"\s+", " ", text[a:b]).strip() for a, b in merged)
    return out if len(out) <= max_len else None


def notice_keyword(notice):
    m = re.match(r"(\d+)\s*(day|month|year)", notice.lower())
    unit = {"day": "Tag", "month": "Monat", "year": "Jahr"}[m.group(2)]
    if m.group(1) == "1":
        # "1 Monat" is often written "einen Monat" or "ein Jahr".
        return f"1 {unit}|einen {unit}|ein {unit}"
    return f"{m.group(1)} {unit}"


def main(base, total=12, out="agents/contract-renewal/cases.csv"):
    base = Path(base)
    csv.field_size_limit(10**8)
    rows = list(csv.DictReader(open(base / "master_clauses.csv", encoding="utf-8")))
    pool = []
    for r in rows:
        law = r["Governing Law-Answer"]
        notice = r["Notice Period To Terminate Renewal- Answer"]
        renewal = r["Renewal Term-Answer"]
        if not all(v and v != "[]" for v in (law, notice, renewal)):
            continue
        # Skip labels that cannot be graded cleanly.
        if ";" in law or ";" in renewal or "/" in notice or law == "United States":
            continue
        if "perpetual" in renewal.lower() or not re.match(r"\d+\s*(day|month|year)", notice.lower()):
            continue
        path = base / "full_contract_txt" / (r["Filename"].rsplit(".", 1)[0] + ".txt")
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        clauses = [c for col in CLAUSES for c in parse_list(r[col])]
        ex = excerpt(text, clauses)
        if ex:
            pool.append((r["Filename"], law, notice, renewal, ex))
    random.seed(7)
    picked = random.sample(pool, 12)
    rest = [p for p in pool if p not in picked]
    picked += random.Random(8).sample(rest, max(0, total - 12))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "prompt", "reference_answer", "must_contain", "must_not_contain", "critical", "source"])
        for i, (name, law, notice, renewal, ex) in enumerate(picked, 1):
            ref = (f"Verlängerung: ja, um {renewal}. Kündigungsfrist gegen die Verlängerung: {notice}. "
                   f"Anwendbares Recht: {law}. (CUAD-Expertenlabel)")
            keys = [notice_keyword(notice), LAW_KEYWORD.get(law.split(",")[0], LAW_KEYWORD.get(law, law.split(",")[0]))]
            w.writerow([f"cr-{i:02d}", f"Vertragsauszug:\n{ex}\n\nFrage: {QUESTION}", ref,
                        ";".join(keys), "", "true", f"CUAD v1, {name}"])
    print(f"wrote {out} from a pool of {len(pool)} contracts")


if __name__ == "__main__":
    args = sys.argv[1:]
    main(args[0] if args else ".cache/cuad/CUAD_v1",
         int(args[1]) if len(args) > 1 else 12,
         args[2] if len(args) > 2 else "agents/contract-renewal/cases.csv")
