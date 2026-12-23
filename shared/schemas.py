"""Source-of-truth Pydantic schemas shared between backend pipeline, reasoning layer, and frontend.

Frontend mirrors these as TypeScript types in `frontend/lib/types.ts`.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


Confidence = Literal["high", "partial", "missing"]
ACMGLabel = Literal["Pathogenic", "Likely Pathogenic", "VUS", "Likely Benign", "Benign"]
EvidenceStatus = Literal["pending", "running", "ok", "partial", "missing", "error"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


MAX_ALLELE_LENGTH = 200
_CHROMOSOMES = {str(n) for n in range(1, 23)} | {"X", "Y"}


class VariantInput(BaseModel):
    """A VCF-style variant: 1-based position, forward-strand alleles, anchor base for indels."""
    chrom: str
    pos: int = Field(ge=1, le=250_000_000)
    ref: str
    alt: str
    assembly: Literal["GRCh38", "GRCh37"] = "GRCh38"

    @field_validator("chrom")
    @classmethod
    def _normalise_chrom(cls, value: str) -> str:
        name = re.sub(r"^chr", "", value.strip(), flags=re.IGNORECASE).upper()
        if name in ("M", "MT"):
            raise ValueError("mitochondrial variants follow different classification rules and are not supported")
        if name not in _CHROMOSOMES:
            raise ValueError("use a chromosome from 1 to 22, X or Y")
        return f"chr{name}"

    @field_validator("ref", "alt")
    @classmethod
    def _normalise_allele(cls, value: str) -> str:
        bases = value.strip().upper()
        if not re.fullmatch(r"[ACGT]+", bases):
            raise ValueError(
                "use only the letters A, C, G and T; for an insertion or deletion include the base "
                "before it, as in a VCF file (for example TCATA to T)"
            )
        if len(bases) > MAX_ALLELE_LENGTH:
            raise ValueError(f"alleles longer than {MAX_ALLELE_LENGTH} bases are not supported")
        return bases

    @model_validator(mode="after")
    def _alleles_differ(self) -> "VariantInput":
        if self.ref == self.alt:
            raise ValueError("the reference and alternate alleles are the same")
        return self


class SourceResult(BaseModel):
    """One pipeline source's payload + provenance."""
    name: str
    status: EvidenceStatus = "pending"
    confidence: Confidence = "missing"
    data: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    elapsed_ms: int | None = None


class AAProperty(BaseModel):
    code: str   # 1-letter
    three: str  # 3-letter
    name: str
    mw: float | None = None
    volume: float | None = None
    hydrophobicity: float | None = None
    charge: int | None = None
    polar: bool | None = None
    aromatic: bool | None = None
    sulfur: bool | None = None
    side_chain: str | None = None
    h_bond: str | None = None
    features: list[str] = Field(default_factory=list)


class AASubstitution(BaseModel):
    """Side-by-side comparison of WT vs variant amino-acid properties."""
    wild_type: AAProperty
    variant: AAProperty
    delta_volume: float | None = None
    delta_hydrophobicity: float | None = None
    delta_charge: int | None = None
    summary_flags: list[str] = Field(default_factory=list)  # human-readable change descriptors


class SpliceAIScores(BaseModel):
    """SpliceAI delta scores; `max_delta` is the largest of the four."""
    max_delta: float
    acceptor_gain: float | None = None
    acceptor_loss: float | None = None
    donor_gain: float | None = None
    donor_loss: float | None = None


class TranscriptConsequence(BaseModel):
    transcript_id: str | None = None
    transcript_biotype: str | None = None
    gene_symbol: str | None = None
    canonical: bool = False
    mane_select: str | None = None
    refseq_match: str | None = None  # NM_ accession when present
    hgvs_c: str | None = None
    hgvs_p: str | None = None
    consequence: str | None = None
    impact: str | None = None
    aa_position: int | None = None
    aa_ref: str | None = None  # 1-letter
    aa_alt: str | None = None  # 1-letter


class TranscriptStructure(BaseModel):
    """Exon lengths in reading order. Decides whether a shortened transcript survives."""
    exon_lengths: list[int]
    cds_start: int   # bases of the transcript before the start codon
    cds_length: int  # including the stop codon

    @property
    def last_junction(self) -> int:
        return sum(self.exon_lengths[:-1])

    @property
    def protein_length(self) -> int:
        return self.cds_length // 3 - 1

    def coding_bases(self, exon: int) -> tuple[int, int]:
        """First and last coding base of an exon (counted from 1), as positions in the coding sequence."""
        start = sum(self.exon_lengths[:exon - 1]) - self.cds_start
        return max(1, start + 1), min(self.cds_length, start + self.exon_lengths[exon - 1])


class VEPAnnotation(BaseModel):
    gene_symbol: str | None = None
    transcript_id: str | None = None
    hgvs_c: str | None = None
    hgvs_p: str | None = None
    consequence: str | None = None
    impact: str | None = None
    rs_id: str | None = None
    uniprot_accession: str | None = None
    sift: dict[str, Any] | None = None
    polyphen: dict[str, Any] | None = None
    cadd: float | None = None
    alphamissense: float | None = None
    alphamissense_class: str | None = None
    spliceai: SpliceAIScores | None = None
    exon: str | None = None    # "25/28"
    intron: str | None = None
    structure: TranscriptStructure | None = None  # only for variants that may destroy the transcript
    aa_change: dict[str, Any] | None = None  # {ref, alt, position, ref1letter, alt1letter}
    aa_substitution: AASubstitution | None = None
    transcripts: list[TranscriptConsequence] = Field(default_factory=list)
    # Strand of the canonical transcript on the reference genome.
    # 1 = sense (+); -1 = antisense (−). Antisense genes need a strand
    # explainer because genomic ref/alt is reverse-complemented vs HGVS.c.
    gene_strand: int | None = None
    genomic_ref: str | None = None  # the literal ref base on + strand
    genomic_alt: str | None = None  # the literal alt base on + strand
    coding_ref: str | None = None   # same change read on the transcript strand
    coding_alt: str | None = None


class LiftoverInfo(BaseModel):
    """Cross-assembly liftover + the wrong-assembly disambiguation trap."""
    source_assembly: str | None = None  # what the user gave us
    source_pos: int | None = None
    target_assembly: str | None = None  # the *other* build
    target_pos: int | None = None
    target_chrom: str | None = None
    # Gene that overlaps the *input pos number* if it were (mis-)interpreted as
    # the other assembly. If this differs from the actual gene, we warn.
    wrong_assembly_gene: str | None = None
    ambiguity_warning: bool = False


class PopulationCount(BaseModel):
    id: str
    ac: int
    an: int
    af: float
    faf95: float  # lower bound of the 95% confidence interval on the allele frequency


class GnomadFreq(BaseModel):
    """Exome and genome counts are added together, not compared."""
    found: bool = False
    # Only looked up when the variant was not found: the share of people with at least 20 reads here.
    covered: float | None = None
    ac: int | None = None
    an: int | None = None
    af_global: float | None = None
    af_populations: dict[str, float] = Field(default_factory=dict)
    populations: list[PopulationCount] = Field(default_factory=list)
    # Highest frequency among the large continental groups; what BA1, BS1 and PM2 look at.
    grpmax_population: str | None = None
    grpmax_af: float | None = None
    grpmax_faf95: float | None = None
    homozygote_count: int | None = None
    hemizygote_count: int | None = None
    flags: list[str] = Field(default_factory=list)
    has_amr: bool = False  # Latin-American chromosomes were sequenced here, whatever the allele count
    amr_ac: int | None = None
    amr_an: int | None = None
    notes: str | None = None


class ClinVarNeighbour(BaseModel):
    """A different ClinVar variant that changes the same amino acid (evidence for PS1 or PM5)."""
    accession: str | None = None
    title: str | None = None
    hgvs_p: str | None = None
    clinical_significance: str | None = None
    star_rating: int | None = None
    same_amino_acid_change: bool = False


class ClinVarRecord(BaseModel):
    """The ClinVar record for exactly this allele. All fields are empty when there is none."""
    clinical_significance: str | None = None
    review_status: str | None = None
    star_rating: int | None = None
    conditions: list[str] = Field(default_factory=list)
    last_evaluated: str | None = None
    accession: str | None = None
    title: str | None = None
    same_residue: list[ClinVarNeighbour] = Field(default_factory=list)


class LiteratureHit(BaseModel):
    pmid: str | None = None
    doi: str | None = None
    title: str
    journal: str | None = None
    year: int | None = None
    abstract: str | None = None
    language: str = "en"
    relevance_score: float = 0.0
    matched_aliases: list[str] = Field(default_factory=list)
    mentions_variant: bool = False  # the title or abstract names this variant, not just the gene
    is_case_report: bool = False
    is_functional_study: bool = False  # keyword match only; nobody has read the result


class StructuralAnalysis(BaseModel):
    uniprot_accession: str | None = None
    af_pdb_url: str | None = None
    af_mean_plddt: float | None = None
    variant_residue_plddt: float | None = None
    variant_residue_plddt_band: str | None = None  # "very high" | "confident" | "low" | "very low"
    alphamissense_score: float | None = None
    alphamissense_class: str | None = None
    domain_at_position: str | None = None
    functional_site: str | None = None         # what the residue does, when it is a known critical site
    functional_site_source: str | None = None  # UniProt accession or literature citation
    in_disulfide_bond: bool = False
    # Set when the transcript and the UniProt sequence disagree at this position, so that
    # nothing positional from UniProt, InterPro or AlphaFold can be trusted.
    numbering_mismatch: bool = False


class SequenceAnnotation(BaseModel):
    position: int             # absolute residue number on the protein
    relative: int             # offset from the variant residue (negative = upstream)
    kind: str                 # "variant" | "active_site" | "binding_site" | "domain_start" | "domain_end" | "motif" | "modified"
    label: str | None = None  # human-readable description


class SequenceContext(BaseModel):
    """A ±N residue strip around the variant for visual display."""
    accession: str | None = None
    start: int | None = None              # 1-based start of the displayed strip
    end: int | None = None                # 1-based end (inclusive)
    sequence: str | None = None           # the slice itself (uppercase)
    variant_position: int | None = None   # absolute residue number of the variant
    variant_offset: int | None = None     # 0-based index within `sequence`
    variant_ref: str | None = None        # 1-letter
    variant_alt: str | None = None        # 1-letter
    annotations: list[SequenceAnnotation] = Field(default_factory=list)


class AlphaGenomeTrack(BaseModel):
    name: str | None = None              # human-readable track label
    biosample: str | None = None         # tissue / cell line
    max_abs_delta: float | None = None
    sum_abs_delta: float | None = None


class AlphaGenomeModality(BaseModel):
    output_type: str                       # rna_seq | splice_sites | atac | cage | …
    n_tracks: int = 0
    max_abs_delta: float | None = None
    sum_abs_delta: float | None = None
    sparkline: list[float] = Field(default_factory=list)  # mean Δ across tracks, length ≤64
    sparkline_window: int | None = None    # half-window in bp around variant
    tracks: list[AlphaGenomeTrack] = Field(default_factory=list)


class AlphaGenomePrediction(BaseModel):
    splice_delta: float | None = None
    expression_delta: float | None = None  # raw difference in predicted signal, not a fold change
    chromatin_accessibility_delta: float | None = None
    liver_tracks_used: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)
    modalities: list[AlphaGenomeModality] = Field(default_factory=list)


class DiseaseEntity(BaseModel):
    name: str
    abbrev: str | None = None
    inheritance: str | None = None
    residual_activity: str | None = None
    age_onset: str | None = None
    ggt: str | None = None
    features: list[str] = Field(default_factory=list)


class LiverContext(BaseModel):
    in_panel: bool = False
    panel_entry: dict[str, Any] | None = None
    gtex_liver_tpm: float | None = None
    reactome_pathways: list[str] = Field(default_factory=list)
    kegg_pathways: list[str] = Field(default_factory=list)
    disease_spectrum: list[DiseaseEntity] = Field(default_factory=list)


class ACMGCriterion(BaseModel):
    code: str  # PVS1, PS1, ..., BP7
    weight: int  # points it carries (Tavtigian 2020); counted only when `applied`
    applied: bool  # False = worth a person's attention, but not counted
    strength: str | None = None  # "Supporting" | "Moderate" | "Strong" | "Very strong" | "Stand-alone"
    rationale: str | None = None


class ACMGNotAssessed(BaseModel):
    code: str
    reason: str


class ACMGResult(BaseModel):
    label: ACMGLabel
    score: int
    posterior: float | None = None
    confidence: Literal["High", "Medium", "Low"] = "Low"
    confidence_reason: str | None = None
    criteria: list[ACMGCriterion] = Field(default_factory=list)
    not_assessed: list[ACMGNotAssessed] = Field(default_factory=list)
    points_to_next: str | None = None  # e.g. "1 point short of Likely Pathogenic"
    clinvar_agreement: Literal["agrees", "disagrees", "no_assertion"] = "no_assertion"
    clinvar_message: str | None = None
    notes: list[str] = Field(default_factory=list)


class EvidencePacket(BaseModel):
    """Everything the pipeline gathered; the input to the classifier and to the written synthesis."""
    variant: VariantInput
    annotation: VEPAnnotation | None = None
    liftover: LiftoverInfo | None = None
    gnomad: GnomadFreq | None = None
    clinvar: ClinVarRecord | None = None
    uniprot: dict[str, Any] | None = None
    interpro: dict[str, Any] | None = None
    literature: list[LiteratureHit] = Field(default_factory=list)
    alphagenome: AlphaGenomePrediction | None = None
    structure: StructuralAnalysis | None = None
    sequence_context: SequenceContext | None = None
    liver_context: LiverContext | None = None
    acmg: ACMGResult | None = None
    sources: list[SourceResult] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=utcnow)


class SynthesisSection(BaseModel):
    verdict: str | None = None
    evidence_synthesis: str | None = None
    conflict_resolution: str | None = None
    evidence_gaps: str | None = None
    clinical_recommendation: str | None = None


class Report(BaseModel):
    job_id: str
    variant: VariantInput
    evidence: EvidencePacket
    synthesis: SynthesisSection | None = None
    synthesis_error: str | None = None  # why the written explanation is missing or incomplete
    raw_synthesis_markdown: str | None = None
    thinking_log: str | None = None
    generated_at: datetime = Field(default_factory=utcnow)
