"""A slip in this arithmetic produces a correct-looking report about the wrong variant."""
import pytest
from pydantic import ValidationError

from backend.pipeline.variant import (
    Minimal, VariantError, check_reference, left_align, matches_spdi, reverse_complement, trim, vep_region,
)
from shared.schemas import VariantInput


def V(text: str, assembly: str = "GRCh38") -> VariantInput:
    chrom, pos, ref, alt = text.split()
    return VariantInput(chrom=chrom, pos=int(pos), ref=ref, alt=alt, assembly=assembly)


CITRIN_DEL = V("7 96189371 TCATA T")  # SLC25A13 c.852_855del, the common East Asian allele


@pytest.mark.parametrize("raw", ["7", "chr7", "CHR7", " chr7 "])
def test_chromosome_spellings_become_one(raw):
    assert VariantInput(chrom=raw, pos=1, ref="a", alt="g").chrom == "chr7"


@pytest.mark.parametrize("bad", [
    dict(chrom="23"), dict(chrom="MT"), dict(chrom="rs738409"), dict(pos=0), dict(ref="-"), dict(ref=""),
    dict(alt="<DEL>"), dict(alt="N"), dict(ref="A", alt="a"), dict(ref="A" * 201),
])
def test_impossible_input_is_refused(bad):
    with pytest.raises(ValidationError):
        VariantInput(**{"chrom": "7", "pos": 100, "ref": "A", "alt": "G", **bad})


def test_trim():
    assert trim(10, "A", "G") == Minimal(10, "A", "G")
    assert trim(10, "TCATA", "T") == Minimal(11, "CATA", "")
    assert trim(10, "T", "TCATA") == Minimal(11, "", "CATA")
    assert trim(10, "CAG", "CTG") == Minimal(11, "A", "T")
    assert trim(10, "ACGT", "ATT") == Minimal(11, "CG", "T")


@pytest.mark.parametrize("variant, expected", [
    ("7 87408188 T C", ("7:87408188-87408188:1", "C")),
    ("7 96189371 TCATA T", ("7:96189372-96189375:1", "-")),
    ("7 100 T TCATA", ("7:101-100:1", "CATA")),        # Ensembl writes an insertion as start = end + 1
    ("7 100 ACGT ATT", ("7:101-102:1", "T")),          # used to drop the inserted base
    ("X 100 AC GT", ("X:100-101:1", "GT")),
])
def test_vep_region(variant, expected):
    assert vep_region(V(variant)) == expected


def test_reverse_complement_reverses():
    assert reverse_complement("TCATA") == "TATGA"  # complement alone would give AGTAT


def test_left_align_deletion_and_insertion():
    # Genome G A A A A T at positions 10 to 15: deleting the last A is deleting the first.
    # The second argument is the sequence up to the base before the first changed one.
    assert left_align(V("1 13 AA A"), "CGAA") == V("1 10 GA G")
    assert left_align(V("1 14 A AA"), "CGAAA") == V("1 10 G GA")
    assert left_align(V("1 10 A G"), "CCC") == V("1 10 A G")


def test_spdi_same_deletion_written_differently():
    # ClinVar writes out the whole repeat: TCATACATA > TCATA.
    spdi = "NC_000007.14:96189370:TCATACATA:TCATA"
    assert matches_spdi(CITRIN_DEL, spdi)
    assert matches_spdi(V("7 96189375 ACATA A"), spdi)
    assert not matches_spdi(V("7 96189371 TCAT T"), spdi)


def test_spdi_other_allele_at_the_same_position_does_not_match():
    h1069q = "NC_000013.11:51944144:G:T"
    assert matches_spdi(V("13 51944145 G T"), h1069q)
    assert not matches_spdi(V("13 51944145 G A"), h1069q)
    assert not matches_spdi(V("13 51944146 G T"), h1069q)
    assert not matches_spdi(V("13 51944145 G T"), None)


def test_wrong_reference_stops_and_explains_reverse_strand():
    with pytest.raises(VariantError, match="genome has T, but you entered A.*reverse strand.*T>C"):
        check_reference(V("7 87452957 A G"), "T")
    with pytest.raises(VariantError, match="genome build"):
        check_reference(V("7 87452957 C G"), "T")
    check_reference(V("7 87452957 T C"), "T")
    check_reference(V("7 100 T TA"), "-")  # nothing to compare for an insertion
