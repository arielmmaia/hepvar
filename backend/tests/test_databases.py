import pytest

from backend.pipeline.annotate import parse_hgvs_p, pick_transcript
from backend.pipeline import databases
from backend.pipeline.annotate import transcript_structure
from backend.pipeline.databases import coverage_at, faf95, select_clinvar, summarise_gnomad
from backend.pipeline.literature import build_queries, mentions, rank, variant_names
from shared.schemas import LiteratureHit, VariantInput, VEPAnnotation


H1069Q = VariantInput(chrom="13", pos=51944145, ref="G", alt="T")
H1069Q_ANN = VEPAnnotation(gene_symbol="ATP7B", consequence="missense_variant", hgvs_p="p.His1069Gln",
                           hgvs_c="ENST00000242839.10:c.3207C>A", aa_change=parse_hgvs_p("p.His1069Gln"))
TWO_STARS = "criteria provided, multiple submitters, no conflicts"
ONE_STAR = "criteria provided, single submitter"


def record(accession, title, spdis, significance="Pathogenic", review=TWO_STARS):
    return {"accession": accession, "title": title, "significance": significance, "review_status": review,
            "last_evaluated": None, "conditions": [], "spdis": spdis}


# ---------- ClinVar ----------

def test_only_the_exact_allele_is_our_clinvar_record():
    records = [
        record("VCV2", "NM_000053.4(ATP7B):c.3207C>T (p.His1069=)", ["NC_000013.11:51944144:G:A"], "Likely benign"),
        record("VCV3", "ATP7B haplotype", ["NC_000013.11:51944144:G:T", "NC_000013.11:51930000:A:G"]),
        record("VCV1", "NM_000053.4(ATP7B):c.3207C>A (p.His1069Gln)", ["NC_000013.11:51944144:G:T"]),
    ]
    best = select_clinvar(records, H1069Q, H1069Q_ANN)
    assert (best.accession, best.clinical_significance, best.star_rating) == ("VCV1", "Pathogenic", 2)


def test_no_exact_allele_means_no_record():
    other = [record("VCV2", "NM_000053.4(ATP7B):c.3207C>T (p.His1069=)", ["NC_000013.11:51944144:G:A"])]
    assert select_clinvar(other, H1069Q, H1069Q_ANN).accession is None


def test_two_records_for_one_allele_prefers_the_better_reviewed():
    spdi = ["NC_000013.11:51944144:G:T"]
    got = select_clinvar([record("VCV1", "x", spdi, review=ONE_STAR), record("VCV9", "x", spdi)], H1069Q, H1069Q_ANN)
    assert got.accession == "VCV9"


def test_other_changes_of_the_same_residue_are_kept_apart():
    got = select_clinvar([
        record("VCV5", "NM_000053.4(ATP7B):c.3205C>T (p.His1069Tyr)", ["NC_000013.11:51944146:G:A"]),
        record("VCV6", "NM_000053.4(ATP7B):c.3207C>G (p.His1069Gln)", ["NC_000013.11:51944144:G:C"]),
        record("VCV7", "NM_000053.4(ATP7B):c.3204del (p.His1069fs)", ["NC_000013.11:51944146:GG:G"]),
        record("VCV8", "NM_000053.4(ATP7B):c.3209C>G (p.Pro1070Arg)", ["NC_000013.11:51944142:G:C"]),
    ], H1069Q, H1069Q_ANN)
    assert [(n.accession, n.same_amino_acid_change) for n in got.same_residue] == [("VCV5", False), ("VCV6", True)]


@pytest.mark.parametrize("status, stars", [
    ("criteria provided, conflicting classifications", 1), ("reviewed by expert panel", 3),
    ("no assertion criteria provided", 0),
])
def test_review_stars(status, stars):
    rec = record("VCV1", "x", ["NC_000013.11:51944144:G:T"], review=status)
    assert select_clinvar([rec], H1069Q, H1069Q_ANN).star_rating == stars


# ---------- gnomAD ----------

def block(**pops):
    return {"ac": sum(a for a, _ in pops.values()), "an": sum(n for _, n in pops.values()), "homozygote_count": 1,
            "populations": [{"id": k, "ac": a, "an": n} for k, (a, n) in pops.items()], "flags": []}


def test_exomes_and_genomes_are_pooled():
    g = summarise_gnomad({"exome": block(nfe=(10, 100_000)), "genome": block(nfe=(30, 100_000))})
    assert (g.ac, g.an, g.af_global, g.homozygote_count) == (40, 200_000, 40 / 200_000, 2)


def test_zero_latin_american_carriers_is_data_not_missing_data():
    g = summarise_gnomad({"exome": block(amr=(0, 44_724), nfe=(1, 100_000)), "genome": None})
    assert g.has_amr and g.amr_an == 44_724
    assert "44,724 Latin-American" in g.notes


def test_founder_and_tiny_groups_do_not_set_the_maximum():
    g = summarise_gnomad({"exome": block(nfe=(100, 100_000), asj=(900, 10_000), sas=(5, 100)), "genome": None})
    assert g.grpmax_population == "nfe"


def test_subgroups_are_not_counted_as_populations():
    b = block(nfe=(1, 1000))
    b["populations"] += [{"id": i, "ac": 1, "an": 10} for i in ("nfe_XX", "XY", "hgdp:french", "1kg:pel")]
    assert [p.id for p in summarise_gnomad({"exome": b, "genome": None}).populations] == ["nfe"]


def test_absent_from_gnomad():
    g = summarise_gnomad(None, 0.98)
    assert not g.found and g.af_global is None and g.covered == 0.98
    assert "98% of people" in g.notes


def test_coverage_is_read_at_the_variant_not_nearby():
    def body(**kw):
        return {"data": {"region": {"coverage": kw}}}
    exome = [{"pos": 99, "over_20": 1}, {"pos": 100, "over_20": 0.1}]
    assert coverage_at(body(exome=exome, genome=[{"pos": 100, "over_20": 0.9}]), 100) == 0.9
    assert coverage_at(body(exome=exome, genome=None), 100) == 0.1
    assert coverage_at(body(exome=[], genome=[]), 100) == 0


async def test_failed_coverage_lookup_keeps_the_answer_but_marks_it(monkeypatch):
    async def post(query, variables):
        if "region" in query:
            raise ConnectionError("down")
        return {"data": {"variant": None}, "errors": [{"message": "Variant not found"}]}
    monkeypatch.setattr(databases, "_gnomad_post", post)
    body = await databases._gnomad_variant(H1069Q)
    assert body["error"] and "covered" not in body


def test_clinvar_dates_and_conditions_are_readable():
    slim = databases._slim_clinvar({"germline_classification": {
        "last_evaluated": "2026/11/01 00:00",
        "trait_set": [{"trait_name": "Wilson disease"}, {"trait_name": "not provided"}]}})
    assert (slim["last_evaluated"], slim["conditions"]) == ("2026-11-01", ["Wilson disease"])


def test_faf95_matches_the_poisson_bound():
    assert faf95(0, 1000) == 0
    assert faf95(1, 1) == pytest.approx(0.0513, abs=1e-3)   # -ln(0.95)
    assert faf95(10, 1) == pytest.approx(5.425, abs=0.01)
    assert faf95(501, 1) == pytest.approx(464.8, rel=0.01)  # the approximation joins smoothly


# ---------- VEP ----------

def test_protein_names():
    assert parse_hgvs_p("ENSP1:p.Tyr1043Cys")["alt1letter"] == "C"
    assert parse_hgvs_p("p.Arg176Ter")["alt1letter"] == "*"
    assert parse_hgvs_p("p.Arg176*")["alt"] == "Ter"
    fs = parse_hgvs_p("p.Met285ProfsTer2")
    assert (fs["position"], fs["alt"]) == (285, None)  # not a methionine-to-proline change
    assert parse_hgvs_p("p.His1069=") is None


def tx(gene, term, **kw):
    return {"gene_id": gene, "gene_symbol": gene, "transcript_id": kw.pop("id", gene), "consequence_terms": [term],
            "biotype": "protein_coding", **kw}


def test_transcript_choice():
    beside = tx("NEIGHBOUR", "downstream_gene_variant", canonical=1, id="N1")
    short = tx("ABCB4", "missense_variant", id="A2")
    mane = tx("ABCB4", "missense_variant", id="A1", mane_select="NM_000443.4")
    assert pick_transcript([beside, short, mane])["transcript_id"] == "A1"
    # A gene from the liver panel wins over an overlapping gene that is not in it.
    assert pick_transcript([tx("OTHER", "stop_gained", canonical=1), short])["transcript_id"] == "A2"
    assert pick_transcript([]) == {}


# ---------- literature ----------

def test_variant_names_match_whole_words_only():
    names = variant_names(H1069Q_ANN)
    assert mentions("the common H1069Q mutation", names)
    assert mentions("c.3207C>A (p.His1069Gln)", names)
    assert not mentions("the H1069QX construct and TH1069Q", names)


def test_the_same_change_in_another_protein_is_dropped():
    hits = [LiteratureHit(title="H1069Q in a plant kinase", mentions_variant=True),
            LiteratureHit(title="ATP7B H1069Q in Wilson disease", mentions_variant=True),
            LiteratureHit(title="ATP7B expression", is_functional_study=True)]
    assert [h.title for h in rank(hits, "ATP7B", ["Wilson disease"])] == [
        "ATP7B H1069Q in Wilson disease", "ATP7B expression"]


def test_no_gene_no_search():
    assert build_queries(VEPAnnotation()) == []


@pytest.mark.parametrize("strand, exons", [(1, [[1, 100], [201, 300]]), (-1, [[201, 300], [1, 100]])])
def test_exon_lengths_follow_the_reading_direction(strand, exons):
    t = transcript_structure({"strand": strand, "exons": exons, "cds": [91, 250]})
    assert (t.exon_lengths, t.cds_length, t.last_junction) == ([100, 100], 60, 100)
    assert t.cds_start == (90 if strand == 1 else 50)
    assert t.coding_bases(1) == ((1, 10) if strand == 1 else (1, 50))
    assert t.coding_bases(2) == ((11, 60) if strand == 1 else (51, 60))
