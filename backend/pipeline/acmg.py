"""ACMG/AMP classification from the evidence HepVar can gather by itself.

The rules are the 2015 ACMG/AMP criteria (Richards, PMID 25741868) scored with the points
system of Tavtigian 2020 (PMID 32720330) and refined with the ClinGen recommendations
cited next to each rule. Thresholds are ClinGen's unless a comment says they are ours.

Two principles keep the result honest:

* A criterion counts only when the data establish it. If a person has to read something
  first (does this paper really show damage?), it is listed with `applied=False` and adds
  no points.
* Nothing is counted twice. ClinVar's verdict is compared with ours rather than added to
  it, and correlated predictors count once.

Half of the ACMG criteria need the patient or the family. HepVar cannot see those, lists
them in `not_assessed`, and will therefore often stop at "uncertain" where a clinic with
the full picture would not.
"""
from __future__ import annotations

import re

from shared.schemas import (
    ACMGCriterion, ACMGNotAssessed, ACMGResult, ClinVarRecord, EvidencePacket, GnomadFreq, VEPAnnotation,
)


PRIOR = 0.10
SUPPORTING, MODERATE, STRONG, VERY_STRONG = 1, 2, 4, 8
_STRENGTH = {1: "Supporting", 2: "Moderate", 3: "Moderate", 4: "Strong", 8: "Very strong"}

# Ghosh 2018 (PMID 30311383), Table 1: common alleles that BA1 must not call benign. The
# ninth entry, an ACAD9 5' UTR duplication, has no protein name and is not listed here.
BA1_EXCEPTIONS = {
    ("HFE", "p.Cys282Tyr"), ("HFE", "p.His63Asp"), ("GJB2", "p.Val37Ile"), ("MEFV", "p.Pro369Ser"),
    ("MEFV", "p.Arg408Gln"), ("PIBF1", "p.Arg405Gln"), ("ACADS", "p.Arg171Trp"), ("BTD", "p.Asp444His"),
}
BA1_FREQUENCY = 0.05
# ClinGen leaves these two to each gene's expert panel. No panel covers these genes as a
# group, so these are HepVar's own cautious defaults.
BS1_FREQUENCY = 0.01
PM2_FREQUENCY = {"recessive": 1e-4, "other": 1e-5}

NMD_CONSEQUENCES = {"stop_gained", "frameshift_variant"}
SPLICE_SITE = {"splice_donor_variant", "splice_acceptor_variant"}
LENGTH_CHANGE = {"inframe_insertion", "inframe_deletion", "stop_lost"}

NEEDS_PATIENT_DATA = [
    ("PP4", "Does the patient's phenotype point specifically to this gene?"),
    ("PM3", "For a recessive disease: is there a second pathogenic variant on the other copy of the gene?"),
    ("PP1 / BS4", "Does the variant travel with the disease in the family?"),
    ("PS2 / PM6", "Did the variant arise new in the patient (parents tested)?"),
    ("PS4", "How many unrelated patients carry it, compared with controls?"),
    ("BS2", "Has it been seen in healthy adults with the genotype that should cause disease?"),
    ("BP2 / BP5", "Is there another genetic explanation for the disease?"),
]


def posterior(points: int) -> float:
    """Tavtigian: 8 points equal odds of 350 to 1, starting from a 10% prior."""
    odds = 350 ** (points / 8)
    return odds * PRIOR / ((odds - 1) * PRIOR + 1)


def label_for(points: int) -> str:
    if points >= 10:
        return "Pathogenic"
    if points >= 6:
        return "Likely Pathogenic"
    if points <= -7:
        return "Benign"
    # The points paper puts "Likely Benign" at -1. The 2015 guideline asks for at least two
    # supporting lines, and one weak prediction is thin ground for reassurance, so we do too.
    if points <= -2:
        return "Likely Benign"
    return "VUS"


def _direction(significance: str | None) -> str | None:
    """'pathogenic', 'benign' or 'uncertain' for a ClinVar significance; None when it has none."""
    s = (significance or "").lower()
    if "conflicting" in s or "uncertain" in s:
        return "uncertain"
    if "pathogenic" in s:
        return "pathogenic"
    if "benign" in s:
        return "benign"
    return None


class _Score:
    def __init__(self) -> None:
        self.criteria: list[ACMGCriterion] = []
        self.notes: list[str] = []

    def add(self, code: str, weight: int, rationale: str, *, applied: bool = True) -> None:
        strength = "Stand-alone" if code == "BA1" else _STRENGTH[abs(weight)]
        self.criteria.append(ACMGCriterion(
            code=code, weight=weight, applied=applied, strength=strength, rationale=rationale))

    def has(self, code: str) -> bool:
        return any(c.code == code and c.applied for c in self.criteria)

    @property
    def points(self) -> int:
        return sum(c.weight for c in self.criteria if c.applied)


# ---------- one function per kind of evidence ----------

def _population(s: _Score, ann: VEPAnnotation, freq: GnomadFreq | None, inheritance: str) -> None:
    if freq is None:
        s.notes.append("gnomAD could not be reached, so frequency (PM2, BS1, BA1) was not assessed. Run it again later.")
        return
    recessive = "AR" in inheritance
    if not freq.found:
        s.add("PM2", SUPPORTING, "Not seen in gnomAD v4.1. Counted as supporting only, per ClinGen: "
                                 "most rare variants are harmless.")
        return
    if freq.grpmax_af is None:
        s.notes.append("Too few people were sequenced at this position in gnomAD to judge its frequency.")
        return
    where = f"{freq.grpmax_af:.2%} in gnomAD's {freq.grpmax_population} group (its highest)"

    if freq.grpmax_af > BA1_FREQUENCY:
        name = (ann.hgvs_p or "").split(":")[-1]
        if (ann.gene_symbol, name) in BA1_EXCEPTIONS:
            s.notes.append(
                f"This allele is common ({where}), but ClinGen lists it as an exception to the "
                "'too common to cause disease' rule (PMID 30311383), so BA1 does not apply.")
            return
        s.add("BA1", -8, f"Too common for a rare single-gene disease: {where}; the limit is 5%. This does not "
                         "exclude a small effect on the risk of a common disease.")
        return
    if freq.grpmax_faf95 > BS1_FREQUENCY:
        if recessive:
            s.notes.append(f"Fairly common ({where}). BS1 is not applied: healthy carriers of a recessive "
                           "allele can be this frequent.")
        else:
            s.add("BS1", -4, f"More common than expected for the disease: {where}.")
        return
    limit = PM2_FREQUENCY["recessive" if recessive else "other"]
    if freq.grpmax_faf95 < limit:
        s.add("PM2", SUPPORTING, f"Very rare in gnomAD: {freq.ac} of {freq.an:,} alleles. Counted as supporting "
                                 "only, per ClinGen: most rare variants are harmless.")
    else:
        s.notes.append(f"Too frequent for PM2 ({where}), too rare to count against it.")


def _loss_of_function(s: _Score, ev: EvidencePacket, ann: VEPAnnotation, panel: dict | None) -> None:
    """PVS1 with the strength levels of Abou Tayoun 2018 (PMID 30192042)."""
    kind = ann.consequence
    if kind not in NMD_CONSEQUENCES | SPLICE_SITE | {"start_lost", "transcript_ablation"}:
        return
    readable = kind.replace("_", " ")
    if panel is None:
        s.notes.append(f"This is a {readable}, but {ann.gene_symbol or 'the gene'} is not in HepVar's liver panel, so "
                       "whether losing the gene causes disease (PVS1) was not judged.")
        return
    gene = panel["symbol"]
    if panel.get("lof_mechanism") is False:
        s.notes.append(f"PVS1 is not applied to this {readable}. {panel['lof_note']}")
        return

    if kind == "transcript_ablation":
        s.add("PVS1", VERY_STRONG, f"Removes the whole {gene} transcript; losing {gene} causes disease.")
    elif kind == "start_lost":
        s.add("PVS1", SUPPORTING, "Removes the start codon. Translation often restarts further along, so ClinGen "
                                  "allows only supporting strength unless an expert shows otherwise.")
    elif kind in SPLICE_SITE:
        s.add("PVS1", STRONG, f"Destroys an essential splice site in {gene}. Kept at strong because HepVar does not "
                              "work out whether the resulting transcript stays in frame.")
    else:
        number, _, total = (ann.exon or "").partition("/")
        if not number or number != total:
            text = f"A {readable} in exon {ann.exon or '?'} of {gene}. The transcript should be destroyed, and losing {gene} causes disease."
            if number.isdigit() and total.isdigit() and int(number) == int(total) - 1:
                text += (" Check the position: if the new stop falls in the last 50 bases of this second-to-last "
                         "exon, the transcript survives and the strength should be lower.")
            s.add("PVS1", VERY_STRONG, text)
            return
        length = (ev.uniprot or {}).get("length")
        position = (ann.aa_change or {}).get("position")
        lost = (length - position + 1) / length if length and position else None
        strong = lost is not None and lost > 0.10
        s.add("PVS1", STRONG if strong else MODERATE,
              f"A {readable} in the last exon of {gene}, where a shortened protein is made instead of none"
              + (f"; about {lost:.0%} of the protein is lost." if lost is not None else "."))


def _computational(s: _Score, ev: EvidencePacket, ann: VEPAnnotation) -> None:
    """PP3 and BP4 from one calibrated tool; BP7 for silent changes.

    AlphaMissense intervals: Bergquist 2025 (PMID 40084623, Table 1). CADD, used only when
    AlphaMissense has no score: Pejaver 2022 (PMID 36413997, Table 2). SpliceAI: Walker
    2023 (PMID 37352859). SIFT and PolyPhen are displayed but not counted, because adding
    up correlated tools exaggerates the evidence.
    """
    splice = ann.spliceai.max_delta if ann.spliceai else None
    # A canonical splice-site change already has PVS1 for the same reason (PMID 30192042).
    splice_damage = splice is not None and splice >= 0.2 and not s.has("PVS1")
    weight, text = 0, ""

    if ann.consequence == "missense_variant":
        score = ev.structure.alphamissense_score if ev.structure else ann.alphamissense
        if score is not None:
            tool = f"AlphaMissense score {score:.3f}"
            weight = (4 if score >= 0.990 else 2 if score >= 0.906 else 1 if score >= 0.792 else
                      -2 if score <= 0.099 else -1 if score <= 0.169 else 0)
        elif ann.cadd is not None:
            tool = f"CADD score {ann.cadd:.1f} (AlphaMissense has none for this change)"
            weight = (2 if ann.cadd >= 28.1 else 1 if ann.cadd >= 25.3 else
                      -2 if ann.cadd <= 17.3 else -1 if ann.cadd <= 22.7 else 0)
        else:
            tool = ""
            s.notes.append("No calibrated predictor has a score for this change, so its effect on the protein was not predicted.")
        if weight:
            meaning = "damage" if weight > 0 else "no damage"
            text = f"{tool}, in the range calibrated as {_STRENGTH[abs(weight)].lower()} evidence of {meaning}."
        elif tool:
            s.notes.append(f"{tool} falls in the range that calibration studies found uninformative.")

    if splice_damage and weight <= 1:
        weight, text = SUPPORTING, f"SpliceAI predicts altered splicing (score {splice:.2f}; 0.20 or more counts)."
    if weight > 0:
        # Pejaver 2022: PM1 and PP3 overlap, so together they are limited to strong.
        if s.has("PM1") and weight + MODERATE > STRONG:
            weight = STRONG - MODERATE
            text += " Reduced to moderate, because ClinGen limits PM1 and PP3 together to 4 points."
        s.add("PP3", weight, text)
    elif weight < 0:
        s.add("BP4", weight, text)
    elif splice is not None and splice <= 0.1 and _is_silent(ann):
        s.add("BP4", -SUPPORTING, f"SpliceAI predicts no effect on splicing (score {splice:.2f}; 0.10 or less counts).")
        s.add("BP7", -SUPPORTING, "Does not change the protein and is not predicted to alter splicing.")


def _is_silent(ann: VEPAnnotation) -> bool:
    """Synonymous, or intronic at +7 / -21 or deeper."""
    if ann.consequence == "synonymous_variant":
        return True
    m = re.search(r"c\.[-*]?\d+([+-])(\d+)", ann.hgvs_c or "")
    if ann.consequence != "intron_variant" or not m:
        return False
    return int(m.group(2)) >= (7 if m.group(1) == "+" else 21)


def _location(s: _Score, ev: EvidencePacket, ann: VEPAnnotation) -> None:
    """PM1. Being somewhere inside a named domain is not enough: most proteins are mostly domains."""
    st = ev.structure
    if st is None or ann.consequence != "missense_variant":
        return
    if st.numbering_mismatch:
        s.notes.append("The transcript and the UniProt sequence are numbered differently here, so nothing about "
                       "the residue's position in the protein was used.")
    if st.functional_site:
        s.add("PM1", MODERATE, f"Changes a residue with an established critical role: {st.functional_site} "
                               f"[{st.functional_site_source}].")
    elif st.in_disulfide_bond:
        s.add("PM1", MODERATE, "Removes a cysteine that UniProt records in a disulfide bond. That usually matters, but "
                               "ClinGen leaves it to gene experts whether it counts as PM1.", applied=False)


def _same_residue(s: _Score, ann: VEPAnnotation, cv: ClinVarRecord | None) -> None:
    """PS1 and PM5 from other ClinVar variants at the same amino acid."""
    if cv is None or ann.consequence != "missense_variant":
        return
    known = [n for n in cv.same_residue if _direction(n.clinical_significance) == "pathogenic"]
    if not known:
        return
    # Same change first, then better reviewed, then plainly "Pathogenic" over "Likely".
    known.sort(key=lambda n: (not n.same_amino_acid_change, -(n.star_rating or 0),
                              "likely" in (n.clinical_significance or "").lower()))
    n = known[0]
    code, weight = ("PS1", STRONG) if n.same_amino_acid_change else ("PM5", MODERATE)
    if "likely" in n.clinical_significance.lower():
        weight //= 2
    what = ("The same amino-acid change, caused by a different DNA change," if n.same_amino_acid_change
            else f"A different change of the same amino acid ({n.hgvs_p})")
    text = f"{what} is {n.clinical_significance.lower()} in ClinVar ({n.accession}, {_stars(n.star_rating)})."
    solid = (n.star_rating or 0) >= 2
    if not solid:
        text += " Not counted, because it rests on fewer than two agreeing laboratories."
    s.add(code, weight, text, applied=solid)


def _functional_papers(s: _Score, ev: EvidencePacket) -> None:
    papers = [h for h in ev.literature if h.mentions_variant and h.is_functional_study][:4]
    if papers:
        cites = ", ".join(f"PMID {h.pmid}" if h.pmid else h.title[:60] for h in papers)
        s.add("PS3", STRONG, f"To read: {cites}. The abstract names this variant and describes laboratory experiments. "
                             "If a validated assay shows damage, PS3 can add up to 4 points; if it shows normal "
                             "function, BS3 can remove up to 4.", applied=False)


# ---------- putting it together ----------

def _stars(n: int | None) -> str:
    return "no review stars" if not n else f"{n} review star{'s' if n > 1 else ''}"


def _compare_with_clinvar(cv: ClinVarRecord | None, label: str) -> tuple[str, str]:
    if cv is None:
        return "no_assertion", "ClinVar could not be reached, so the comparison with it is missing. Run it again later."
    if not cv.accession:
        return "no_assertion", "ClinVar has no record of this exact variant."
    theirs = _direction(cv.clinical_significance)
    record = f"ClinVar lists this exact variant as {cv.clinical_significance or 'unclassified'} ({cv.accession}, {_stars(cv.star_rating)})."
    if theirs is None or not cv.star_rating:
        return "no_assertion", record + " That carries no reviewed clinical classification."
    ours = "pathogenic" if "Pathogenic" in label else "benign" if "Benign" in label else "uncertain"
    if theirs == ours:
        return "agrees", record
    if theirs == "uncertain":
        return "disagrees", record + " Laboratories have not reached a firm conclusion, so treat HepVar's result with care."
    if cv.star_rating >= 2:
        return "disagrees", record + (
            " That verdict can draw on patients and experiments that HepVar cannot see. "
            "Where the two differ, rely on ClinVar.")
    return "disagrees", record + " It comes from a single laboratory; check its reasoning on the ClinVar page."


def _confidence(ev: EvidencePacket, points: int, label: str, by_frequency: bool, agreement: str) -> tuple[str, str]:
    """How firmly the label stands. This is not the probability that the variant is pathogenic."""
    failed = [x.name for x in ev.sources if x.status == "error" and x.name in ("gnomad", "clinvar", "structure", "uniprot")]
    if failed:
        return "Low", f"Could not be reached: {', '.join(failed)}."
    if agreement == "disagrees" and (ev.clinvar.star_rating or 0) >= 2:
        return "Low", "A well-reviewed ClinVar classification differs from it."
    if by_frequency:
        return "High", "The frequency alone settles it."
    near = label_for(points + 1) != label or label_for(points - 1) != label
    if label == "VUS":
        return "Low", "One point could change it." if near else "Public evidence alone does not settle it."
    return ("Medium", "One point could change it.") if near else ("High", "It would take at least two points to change it.")


def _to_next(points: int, label: str) -> str | None:
    target = {"VUS": (6, "Likely Pathogenic"), "Likely Pathogenic": (10, "Pathogenic")}.get(label)
    if not target:
        return None
    gap = target[0] - points
    return f"{gap} point{'s' if gap > 1 else ''} short of {target[1]}"


def classify(ev: EvidencePacket) -> ACMGResult:
    ann = ev.annotation or VEPAnnotation()
    panel = ev.liver_context.panel_entry if ev.liver_context else None
    s = _Score()

    _loss_of_function(s, ev, ann, panel)
    _same_residue(s, ann, ev.clinvar)
    _location(s, ev, ann)
    _population(s, ann, ev.gnomad, (panel or {}).get("inheritance") or "")
    if ann.consequence in LENGTH_CHANGE:
        s.add("PM4", MODERATE, "Changes the length of the protein. Check that it is not inside a repeat, where such "
                               "changes are often harmless.")
    _computational(s, ev, ann)
    _functional_papers(s, ev)

    points = s.points
    label = "Benign" if s.has("BA1") else label_for(points)
    agreement, message = _compare_with_clinvar(ev.clinvar, label)
    confidence, reason = _confidence(ev, points, label, s.has("BA1"), agreement)
    if panel is None:
        s.notes.append(f"{ann.gene_symbol or 'This gene'} is not in HepVar's liver panel, so its inheritance and "
                       "disease mechanism were not taken into account.")

    return ACMGResult(
        label=label,  # type: ignore[arg-type]
        score=points,
        posterior=0.001 if s.has("BA1") else round(posterior(points), 4),
        confidence=confidence,  # type: ignore[arg-type]
        confidence_reason=reason,
        criteria=s.criteria,
        not_assessed=[ACMGNotAssessed(code=c, reason=r) for c, r in NEEDS_PATIENT_DATA],
        points_to_next=_to_next(points, label),
        clinvar_agreement=agreement,  # type: ignore[arg-type]
        clinvar_message=message,
        notes=s.notes,
    )
