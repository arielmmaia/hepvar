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

from backend.pipeline.genes import panel_entry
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
# Also ours: a variant counts as absent only where most people in gnomAD were read 20 times.
PM2_COVERAGE = 0.8

NMD_CONSEQUENCES = {"stop_gained", "frameshift_variant"}
SPLICE_SITE = {"splice_donor_variant", "splice_acceptor_variant"}
NEAR_SPLICE = {"intron_variant", "splice_region_variant", "splice_polypyrimidine_tract_variant",
               "splice_donor_region_variant", "splice_donor_5th_base_variant"}
NMD_DISTANCE = 50  # a stop closer than this to the last exon junction does not destroy the transcript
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


def label_for(points: int, benign_lines: int = 2) -> str:
    if points >= 10:
        return "Pathogenic"
    if points >= 6:
        return "Likely Pathogenic"
    if points <= -7:
        return "Benign"
    # The points paper puts "Likely Benign" at -1, the 2015 guideline asks for two supporting
    # lines. One weak prediction is thin ground for reassurance, so at -1 we require both.
    if points <= -2 or (points == -1 and benign_lines >= 2):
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
        if freq.covered is not None and freq.covered >= PM2_COVERAGE:
            s.add("PM2", SUPPORTING, "Not seen in gnomAD v4.1, where this position was sequenced well. Counted as "
                                     "supporting only, per ClinGen: most rare variants are harmless.")
        else:
            why = ("how well this position was sequenced could not be checked" if freq.covered is None else
                   f"only {freq.covered:.0%} of people there were read at least 20 times at this position")
            s.add("PM2", SUPPORTING, f"Not seen in gnomAD v4.1, but {why}, so it may have been missed.", applied=False)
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
    else:
        weight, text = _splice_site(ann, gene) if kind in SPLICE_SITE else _new_stop(ann, gene)
        if weight:
            s.add("PVS1", weight, text)
        else:
            s.notes.append(text)


def _new_stop(ann: VEPAnnotation, gene: str) -> tuple[int, str]:
    """A nonsense or frameshift variant: is the transcript destroyed, or a shortened protein made?"""
    what, t = f"A {ann.consequence.replace('_', ' ')} in exon {ann.exon or '?'} of {gene}", ann.structure
    position = (ann.aa_change or {}).get("position")
    if t is None or not position:
        number, _, total = (ann.exon or "").partition("/")
        if number.isdigit() and total.isdigit() and int(number) < int(total) - 1:
            return VERY_STRONG, f"{what}. The transcript should be destroyed, and losing {gene} causes disease."
        return MODERATE, (f"{what}. Whether the transcript is destroyed or a shortened protein is made could not be "
                          "worked out, so the lower strength is used.")
    shift = re.search(r"fsTer(\d+)$", ann.hgvs_p or "")
    stop = position + int(shift.group(1)) - 1 if shift else position
    if t.cds_start + 3 * stop < t.last_junction - NMD_DISTANCE:
        return VERY_STRONG, (f"{what}. The new stop comes early enough for the cell to destroy the transcript, and "
                             f"losing {gene} causes disease.")
    return _shortened(f"{what}. The new stop is too close to the end for the transcript to be destroyed, so a "
                      "shortened protein is made", (t.protein_length - position + 1) / t.protein_length)


def _splice_site(ann: VEPAnnotation, gene: str) -> tuple[int, str]:
    """Assumes the usual outcome, that the exon next to the lost splice site is skipped."""
    what, t = f"Destroys an essential splice site of {gene}", ann.structure
    intron = (ann.intron or "").partition("/")[0]
    exon = int(intron) + (ann.consequence == "splice_acceptor_variant") if intron.isdigit() else None
    if t is None or exon is None or not 1 < exon <= len(t.exon_lengths):
        return STRONG, f"{what}. Kept at strong, because which exon would be skipped could not be worked out."
    first, last = t.coding_bases(exon)
    bases = last - first + 1
    if bases <= 0:
        return 0, f"{what}, but next to exon {exon}, which holds no protein-coding sequence, so PVS1 was not applied."
    if first == 1:
        return STRONG, f"{what}. Skipping exon {exon} would remove the start codon; what follows is hard to predict."
    if bases % 3 and exon < len(t.exon_lengths) - 1:
        return VERY_STRONG, (f"{what}. Skipping exon {exon} ({bases} bases) shifts the reading frame, so the "
                             f"transcript should be destroyed, and losing {gene} causes disease. A nearby splice "
                             "site can sometimes take over; an RNA test would show it.")
    if last == t.cds_length:
        effect, lost = "removes the end of the protein", bases
    elif bases % 3:
        effect, lost = "shifts the reading frame near the end of the protein", t.cds_length - first + 1
    else:
        effect, lost = "keeps the reading frame, so a shorter protein is made", bases
    return _shortened(f"{what}. Skipping exon {exon} ({bases} bases) {effect}", lost / t.cds_length)


def _shortened(text: str, lost: float) -> tuple[int, str]:
    text += f"; about {lost:.0%} of the protein is lost."
    if lost > 0.10:
        return STRONG, text
    return MODERATE, text + " If the lost part is known to be essential, the strength would be higher."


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
    elif splice is not None and splice <= 0.1 and (_is_silent(ann) or ann.consequence in NEAR_SPLICE):
        s.add("BP4", -SUPPORTING, f"SpliceAI predicts no effect on splicing (score {splice:.2f}; 0.10 or less counts).")
        if _is_silent(ann):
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


def _confidence(ev: EvidencePacket, points: int, label: str, benign_lines: int, by_frequency: bool, agreement: str) -> tuple[str, str]:
    """How firmly the label stands. This is not the probability that the variant is pathogenic."""
    failed = [x.name for x in ev.sources if x.status == "error" and x.name in ("gnomad", "clinvar", "structure", "uniprot")]
    if failed:
        return "Low", f"Could not be reached: {', '.join(failed)}."
    if agreement == "disagrees" and (ev.clinvar.star_rating or 0) >= 2:
        return "Low", "A well-reviewed ClinVar classification differs from it."
    if by_frequency:
        return "High", "The frequency alone settles it."
    near = any(label_for(p, benign_lines) != label for p in (points - 1, points + 1))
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
    # The panel is a local file, so a failed GTEx or Reactome lookup must not hide it.
    panel = (ev.liver_context.panel_entry if ev.liver_context else None) or panel_entry(ann.gene_symbol)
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
    benign_lines = sum(c.applied and c.weight < 0 for c in s.criteria)
    label = "Benign" if s.has("BA1") else label_for(points, benign_lines)
    agreement, message = _compare_with_clinvar(ev.clinvar, label)
    confidence, reason = _confidence(ev, points, label, benign_lines, s.has("BA1"), agreement)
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
