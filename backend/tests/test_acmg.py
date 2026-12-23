"""Rules of the classifier, one behaviour per test.

The packets are built by hand from published numbers. `test_benchmark.py` runs the same
rules on stored database responses for well-known variants.
"""
import pytest

from backend.pipeline.acmg import classify, label_for, posterior
from backend.pipeline.annotate import parse_hgvs_p
from backend.pipeline.genes import panel_entry
from shared.schemas import (
    ClinVarNeighbour, ClinVarRecord, EvidencePacket, GnomadFreq, LiteratureHit, LiverContext, SourceResult,
    SpliceAIScores, StructuralAnalysis, TranscriptStructure, VariantInput, VEPAnnotation,
)


VARIANT = VariantInput(chrom="chr7", pos=87408188, ref="T", alt="C")
ABSENT = GnomadFreq(covered=0.99)


def common(af: float) -> GnomadFreq:
    return GnomadFreq(found=True, ac=int(af * 1e6), an=1_000_000, af_global=af, grpmax_population="nfe",
                      grpmax_af=af, grpmax_faf95=af * 0.99)


def packet(gene="ABCB4", consequence="missense_variant", hgvs_p="p.Ala100Val", am=None, gnomad=common(0.002),
           clinvar=ClinVarRecord(), ann=None, structure=None, **kw) -> EvidencePacket:
    entry = panel_entry(gene)
    return EvidencePacket(
        variant=VARIANT,
        annotation=VEPAnnotation(gene_symbol=gene, consequence=consequence, hgvs_p=hgvs_p,
                                 aa_change=parse_hgvs_p(hgvs_p), **(ann or {})),
        structure=StructuralAnalysis(alphamissense_score=am, **(structure or {})),
        liver_context=LiverContext(in_panel=entry is not None, panel_entry=entry),
        gnomad=gnomad, clinvar=clinvar, **kw,
    )


def applied(result) -> dict[str, int]:
    return {c.code: c.weight for c in result.criteria if c.applied}


def clinvar(significance, stars=2, **kw):
    return ClinVarRecord(accession="VCV1", clinical_significance=significance, star_rating=stars, **kw)


# ---------- scoring ----------

def test_points_and_posterior_agree():
    assert posterior(0) == pytest.approx(0.10)
    assert posterior(6) == pytest.approx(0.90, abs=0.001)  # rounding here used to turn 6 points into VUS
    assert posterior(10) == pytest.approx(0.994, abs=0.001)
    assert [label_for(p) for p in (10, 9, 6, 5, 0, -1, -2, -6, -7)] == [
        "Pathogenic", "Likely Pathogenic", "Likely Pathogenic", "VUS", "VUS", "Likely Benign",
        "Likely Benign", "Likely Benign", "Benign"]


def test_likely_benign_at_minus_one_needs_two_lines_of_evidence():
    rare_and_silent = classify(packet(consequence="synonymous_variant", hgvs_p="p.Ala1=", gnomad=ABSENT,
                                      ann={"spliceai": SpliceAIScores(max_delta=0.0)}))
    one_weak_prediction = classify(packet(am=0.15))
    assert (rare_and_silent.score, rare_and_silent.label) == (-1, "Likely Benign")
    assert (one_weak_prediction.score, one_weak_prediction.label) == (-1, "VUS")


def test_no_evidence_is_uncertain_not_likely_benign():
    r = classify(packet())
    assert (r.label, r.score) == ("VUS", 0)


def test_only_applied_criteria_count():
    r = classify(packet(literature=[LiteratureHit(title="t", pmid="1", mentions_variant=True, is_functional_study=True)]))
    assert [(c.code, c.applied) for c in r.criteria] == [("PS3", False)]
    assert r.score == 0


# ---------- literature ----------

def test_functional_paper_about_another_variant_is_ignored():
    """The original bug: any ABCB4 paper with the word 'functional' gave 4 points."""
    r = classify(packet(literature=[LiteratureHit(title="Functional study of ABCB4 R144Q", is_functional_study=True)]))
    assert r.criteria == []


# ---------- population ----------

@pytest.mark.parametrize("covered, reason", [(0.4, "only 40% of people"), (None, "could not be checked")])
def test_absence_counts_only_where_people_were_sequenced(covered, reason):
    r = classify(packet(gnomad=GnomadFreq(covered=covered)))
    assert applied(r) == {}
    assert [(c.code, c.applied) for c in r.criteria] == [("PM2", False)]
    assert reason in r.criteria[0].rationale


def test_gene_panel_survives_a_failed_expression_lookup():
    ev = packet(gene="ATP7B", consequence="stop_gained", hgvs_p="p.Arg100Ter", ann={"exon": "2/21"})
    expected = applied(classify(ev))
    ev.liver_context = None
    assert "PVS1" in expected
    assert applied(classify(ev)) == expected


def test_common_variant_is_benign_for_recessive_genes_too():
    r = classify(packet(gnomad=common(0.07)))
    assert r.label == "Benign" and applied(r) == {"BA1": -8}


def test_hfe_c282y_is_exempt_from_the_frequency_rule():
    r = classify(packet(gene="HFE", hgvs_p="p.Cys282Tyr", am=0.9585, gnomad=common(0.07)))
    assert "BA1" not in applied(r) and r.label != "Benign"
    assert any("30311383" in n for n in r.notes)


def test_carrier_frequency_does_not_count_against_a_recessive_gene():
    assert applied(classify(packet(gene="SERPINA1", gnomad=common(0.019)))) == {}
    assert applied(classify(packet(gene="JAG1", gnomad=common(0.019)))) == {"BS1": -4}


def test_pm2_is_supporting_and_stricter_for_dominant_genes():
    assert applied(classify(packet(gnomad=ABSENT))) == {"PM2": 1}
    assert applied(classify(packet(gene="ABCB4", gnomad=common(5e-5)))) == {"PM2": 1}
    assert applied(classify(packet(gene="JAG1", gnomad=common(5e-5)))) == {}


def test_gnomad_failure_is_not_absence():
    ev = packet(gnomad=None)
    ev.sources = [SourceResult(name="gnomad", status="error", error="timeout")]
    r = classify(ev)
    assert applied(r) == {} and r.confidence == "Low"
    assert any("could not be reached" in n for n in r.notes)


# ---------- prediction ----------

@pytest.mark.parametrize("score, expected", [
    (0.995, {"PP3": 4}), (0.990, {"PP3": 4}), (0.989, {"PP3": 2}), (0.906, {"PP3": 2}), (0.905, {"PP3": 1}),
    (0.792, {"PP3": 1}), (0.791, {}), (0.564, {}), (0.170, {}), (0.169, {"BP4": -1}), (0.099, {"BP4": -2}),
])
def test_alphamissense_calibration(score, expected):
    assert applied(classify(packet(am=score))) == expected


def test_uncalibrated_predictors_add_nothing():
    ann = {"sift": {"prediction": "deleterious"}, "polyphen": {"prediction": "probably_damaging"}, "cadd": 30}
    assert applied(classify(packet(am=0.5, ann=ann))) == {}
    assert applied(classify(packet(am=None, ann=ann))) == {"PP3": 2}  # CADD stands in, once


def test_pm1_and_pp3_together_stay_within_strong():
    site = {"functional_site": "ATP binding", "functional_site_source": "UniProt"}
    assert applied(classify(packet(am=0.995, structure=site))) == {"PM1": 2, "PP3": 2}
    assert applied(classify(packet(am=0.95, structure=site))) == {"PM1": 2, "PP3": 2}


def test_a_domain_alone_is_not_pm1():
    assert applied(classify(packet(structure={"domain_at_position": "ABC transporter"}))) == {}


def test_splicing_predictions():
    quiet, loud = {"spliceai": SpliceAIScores(max_delta=0.02)}, {"spliceai": SpliceAIScores(max_delta=0.8)}
    silent = dict(consequence="synonymous_variant", hgvs_p="p.His1069=")
    r = classify(packet(**silent, ann=quiet))
    assert applied(r) == {"BP4": -1, "BP7": -1} and r.label == "Likely Benign"
    assert applied(classify(packet(**silent, ann=loud))) == {"PP3": 1}
    assert applied(classify(packet(am=0.05, ann=loud))) == {"PP3": 1}  # harmless to the protein, not to the RNA
    deep = {**quiet, "hgvs_c": "ENST1:c.100+50A>G"}
    near = {**quiet, "hgvs_c": "ENST1:c.100+4A>G"}
    assert applied(classify(packet(consequence="intron_variant", hgvs_p=None, ann=deep))) == {"BP4": -1, "BP7": -1}
    assert applied(classify(packet(consequence="intron_variant", hgvs_p=None, ann=near))) == {"BP4": -1}


# ---------- loss of function ----------

# ATP7B, ENST00000242839: 21 exons, 1465 residues. The last junction lies after c.4124.
ATP7B = TranscriptStructure(
    exon_lengths=[164, 1234, 258, 164, 162, 77, 175, 234, 92, 128, 155, 135, 195, 183, 169, 144, 143, 204, 118, 103, 2361],
    cds_start=113, cds_length=4398)


@pytest.mark.parametrize("consequence, hgvs_p, points", [
    ("stop_gained", "p.Arg100Ter", 8),
    ("stop_gained", "p.Arg1350Ter", 8),             # second-to-last exon, more than 50 bases before its end
    ("stop_gained", "p.Arg1370Ter", 2),             # same exon, too close to its end
    ("frameshift_variant", "p.Val872GlyfsTer6", 8),
    ("frameshift_variant", "p.Arg1340SerfsTer40", 2),  # starts early enough, but the new stop is in the last exon
])
def test_pvs1_for_a_new_stop(consequence, hgvs_p, points):
    r = classify(packet(gene="ATP7B", consequence=consequence, hgvs_p=hgvs_p, ann={"structure": ATP7B}))
    assert applied(r) == {"PVS1": points}


@pytest.mark.parametrize("consequence, intron, points", [
    ("splice_donor_variant", "2/20", 8),      # exon 2, 1234 bases: frame lost
    ("splice_acceptor_variant", "1/20", 8),   # the same exon from its other side
    ("splice_donor_variant", "13/20", 2),     # exon 13, 195 bases: frame kept, 4% of the protein
    ("splice_donor_variant", "20/20", 2),     # exon 20: frame lost, but only at the very end
    ("splice_acceptor_variant", "20/20", 2),  # last exon
    ("splice_donor_variant", "1/20", 4),      # the first exon cannot be skipped
])
def test_pvs1_for_a_lost_splice_site(consequence, intron, points):
    r = classify(packet(gene="ATP7B", consequence=consequence, hgvs_p=None,
                        ann={"structure": ATP7B, "intron": intron, "spliceai": SpliceAIScores(max_delta=1.0)}))
    assert applied(r) == {"PVS1": points}


@pytest.mark.parametrize("kw, points", [
    (dict(consequence="frameshift_variant", ann={"exon": "9/18"}), 8),
    (dict(consequence="stop_gained", hgvs_p="p.Arg50Ter", ann={"exon": "17/18"}), 2),
    (dict(consequence="splice_donor_variant", hgvs_p=None, ann={"intron": "3/17"}), 4),
    (dict(consequence="start_lost", hgvs_p="p.Met1Val"), 1),
])
def test_pvs1_without_the_exon_lengths(kw, points):
    assert applied(classify(packet(gene="SLC25A13", **kw))) == {"PVS1": points}


def test_pvs1_needs_a_gene_that_causes_disease_when_lost():
    kw = dict(consequence="stop_gained", hgvs_p="p.Arg50Ter", ann={"exon": "2/8"})
    assert applied(classify(packet(gene="SLC40A1", **kw))) == {}
    assert applied(classify(packet(gene="TTN", **kw))) == {}


def test_former_gene_symbols_are_recognised():
    for old, new in (("GBA", "GBA1"), ("G6PC", "G6PC1"), ("MUT", "MMUT")):
        assert panel_entry(old) is panel_entry(new) is not None


# ---------- ClinVar ----------

def test_clinvar_is_compared_not_counted():
    r = classify(packet(clinvar=clinvar("Pathogenic")))
    assert r.score == 0 and r.clinvar_agreement == "disagrees"
    assert "rely on ClinVar" in r.clinvar_message
    assert r.confidence == "Low"


@pytest.mark.parametrize("record, expected", [
    (ClinVarRecord(), "no_assertion"),
    (clinvar("Pathogenic", stars=0), "no_assertion"),
    (clinvar("Conflicting classifications of pathogenicity", stars=1), "agrees"),
    (clinvar("Uncertain significance"), "agrees"),
    (clinvar("Benign/Likely benign"), "disagrees"),
    (clinvar("drug response"), "no_assertion"),
])
def test_clinvar_agreement_with_an_uncertain_result(record, expected):
    assert classify(packet(clinvar=record)).clinvar_agreement == expected


def test_same_residue_evidence():
    def with_neighbour(**kw):
        n = ClinVarNeighbour(**{"accession": "VCV2", "hgvs_p": "p.Ala100Asp", "star_rating": 2,
                                "clinical_significance": "Pathogenic", **kw})
        return classify(packet(clinvar=ClinVarRecord(same_residue=[n])))

    assert applied(with_neighbour()) == {"PM5": 2}
    assert applied(with_neighbour(clinical_significance="Likely pathogenic")) == {"PM5": 1}
    assert applied(with_neighbour(same_amino_acid_change=True)) == {"PS1": 4}
    assert applied(with_neighbour(clinical_significance="Benign")) == {}
    single = with_neighbour(star_rating=1)
    assert applied(single) == {} and single.criteria[0].code == "PM5"


# ---------- what the reader is told ----------

def test_missing_patient_evidence_is_named():
    r = classify(packet())
    assert "PP4" in {c.code for c in r.not_assessed}


def test_one_point_short_is_said():
    site = {"functional_site": "A-loop", "functional_site_source": "Kim 2006"}
    r = classify(packet(am=0.9645, gnomad=ABSENT, structure=site))
    assert (r.score, r.label, r.points_to_next, r.confidence) == (5, "VUS", "1 point short of Likely Pathogenic", "Low")
