"use client";
import { use, useEffect, useState } from "react";
import Link from "next/link";
import { motion, AnimatePresence } from "framer-motion";
import { streamJob } from "@/lib/api";
import type { ACMGResult, AlphaGenomePrediction, ClinVarRecord, EvidenceStatus, GnomadFreq, LiftoverInfo, LiteratureHit, LiverContext, Report, SequenceContext, StreamEvent, StructuralAnalysis, VariantInput, VEPAnnotation } from "@/lib/types";
import { EvidenceCard } from "@/components/EvidenceCard";
import { VerdictCard } from "@/components/VerdictCard";
import { AcmgChecklist } from "@/components/AcmgChecklist";
import { ReasoningPane } from "@/components/ReasoningPane";
import { ChatComposer } from "@/components/ChatComposer";
import { StructureViewer } from "@/components/StructureViewer";
import { LiteratureList } from "@/components/LiteratureList";
import { StatusDot } from "@/components/StatusDot";
import { AASubstitutionCard } from "@/components/AASubstitutionCard";
import { TranscriptTable } from "@/components/TranscriptTable";
import { StrandExplainer } from "@/components/StrandExplainer";
import { LiftoverNote } from "@/components/LiftoverNote";
import { PopulationBarChart, percent } from "@/components/PopulationBarChart";
import { DiseaseSpectrumTable } from "@/components/DiseaseSpectrumTable";
import { SequenceContextStrip } from "@/components/SequenceContextStrip";
import { AlphaGenomePanel } from "@/components/AlphaGenomePanel";
import { AudienceToggle } from "@/components/AudienceToggle";
import { useAudience } from "@/lib/audience";
import { CardNarrative } from "@/components/CardNarrative";

const STEP_LABEL: Record<string, string> = {
  annotate: "Ensembl", liftover: "genome build", liver_context: "liver data", gnomad: "gnomAD", clinvar: "ClinVar",
  uniprot: "UniProt", interpro: "InterPro", literature: "papers", alphagenome: "AlphaGenome", structure: "structure",
  acmg: "classification", synthesis: "explanation",
};
const STEPS = Object.keys(STEP_LABEL);

interface StepState { status: EvidenceStatus; data?: any; error?: string }

export default function AnalyzePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [steps, setSteps] = useState<Record<string, StepState>>({});
  const [reasoning, setReasoning] = useState("");
  const [thinking, setThinking] = useState("");
  const [report, setReport] = useState<Report | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [audience, setAudience] = useAudience();

  useEffect(() => {
    setSteps({});
    setReasoning("");
    setThinking("");
    setReport(null);
    setFailure(null);
    return streamJob(id, (ev: StreamEvent) => {
      if (ev.type === "step") setSteps((s) => ({ ...s, [ev.name]: { status: ev.status, data: ev.data, error: ev.error } }));
      else if (ev.type === "reasoning_delta") setReasoning((t) => t + ev.text);
      else if (ev.type === "thinking_delta") setThinking((t) => t + ev.text);
      else if (ev.type === "error") setFailure(ev.text);
      else {
        setReport(ev.data);
        setReasoning(ev.data.raw_synthesis_markdown ?? "");
      }
    });
  }, [id]);

  // The finished report is complete; until then the cards fill from the progress events.
  const ev = report?.evidence;
  const entered: VariantInput | undefined = report?.variant ?? steps.pipeline?.data;
  const ann: VEPAnnotation | undefined = ev?.annotation ?? steps.annotate?.data;
  const liftover: LiftoverInfo | undefined = ev?.liftover ?? steps.liftover?.data;
  const gnomad: GnomadFreq | undefined = ev?.gnomad ?? steps.gnomad?.data;
  const clinvar: ClinVarRecord | undefined = ev?.clinvar ?? steps.clinvar?.data;
  const uniprot: any = ev?.uniprot ?? steps.uniprot?.data;
  const interpro: any = ev?.interpro ?? steps.interpro?.data;
  const literature: LiteratureHit[] = ev?.literature ?? steps.literature?.data?.items ?? [];
  const alphagenome: AlphaGenomePrediction | undefined = ev?.alphagenome ?? steps.alphagenome?.data;
  const structure: StructuralAnalysis | undefined = ev?.structure ?? steps.structure?.data;
  const liver: LiverContext | undefined = ev?.liver_context ?? steps.liver_context?.data;
  const acmg: ACMGResult | undefined = ev?.acmg ?? steps.acmg?.data;
  const seqctx: SequenceContext | undefined = ev?.sequence_context ?? steps.sequence_context?.data;

  const analysed = ev?.variant;
  const shown = analysed ?? entered;
  const converted = entered && analysed && (entered.assembly !== analysed.assembly || entered.pos !== analysed.pos || entered.ref !== analysed.ref);
  const unreachable = STEPS.filter((s) => s !== "synthesis" && ["error", "partial"].includes(steps[s]?.status ?? ""));

  if (failure) {
    return (
      <main className="max-w-[680px] mx-auto px-6 pt-24">
        <Link href="/" className="font-display text-xl font-semibold text-oxblood">HepVar</Link>
        <h1 className="font-display text-3xl text-ink mt-10 mb-3">No report for this variant</h1>
        {entered && <p className="font-mono text-ink2 mb-3">{entered.chrom}:{entered.pos} {entered.ref}&gt;{entered.alt} ({entered.assembly})</p>}
        <p role="alert" className="text-[17px] leading-relaxed text-ink2">{failure}</p>
        <Link href="/" className="inline-block mt-6 rounded-xl bg-oxblood text-surface px-4 py-2">Back to the start</Link>
      </main>
    );
  }

  return (
    <main className="max-w-[1380px] mx-auto px-5 md:px-8 py-6">
      <header className="flex items-start justify-between gap-6 mb-6">
        <Link href="/" className="font-display text-xl font-semibold text-oxblood">HepVar</Link>
        <ul className="hidden md:flex flex-wrap justify-end items-center gap-x-4 gap-y-1 text-[12px] text-muted">
          {STEPS.map((s) => (
            <li key={s} className="flex items-center gap-1.5" title={steps[s]?.error}>
              <StatusDot status={steps[s]?.status ?? "pending"} />
              <span>{STEP_LABEL[s]}</span>
            </li>
          ))}
        </ul>
      </header>

      <motion.section
        initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }}
        className="rounded-3xl bg-ink text-surface px-7 py-5 mb-6 flex items-center justify-between flex-wrap gap-4"
      >
        <div className="min-w-0">
          <h1 className="font-display text-[26px] md:text-[36px] tracking-tightest font-light break-words">
            <span className="font-mono">{shown ? `${shown.chrom}:${shown.pos} ${shown.ref}>${shown.alt}` : "Loading…"}</span>
            {ann?.gene_symbol && <span className="serif-italic text-[#E0A458]"> · {ann.gene_symbol}</span>}
          </h1>
          {ann && (
            <p className="text-[13px] text-surface/80 font-mono mt-1 break-words">
              {[ann.hgvs_c, ann.hgvs_p].map(short).filter(Boolean).join(" · ")} · {ann.consequence?.replace(/_/g, " ")}
              {shown?.assembly && ` · ${shown.assembly}`}
            </p>
          )}
          {converted && (
            <p className="text-[13px] text-surface/80 mt-1">
              You entered {entered!.chrom}:{entered!.pos} {entered!.ref}&gt;{entered!.alt} ({entered!.assembly}).
            </p>
          )}
        </div>
        {liver?.panel_entry && (
          <div className="md:text-right max-w-[40ch]">
            <p className="font-display text-[18px]">{(liver.panel_entry as any).diseases?.join(" · ")}</p>
            <p className="text-[13px] text-surface/80">{(liver.panel_entry as any).pathway}</p>
          </div>
        )}
      </motion.section>

      {unreachable.length > 0 && (
        <p role="alert" className="mb-6 rounded-2xl border border-coral/40 bg-coral/5 px-5 py-3 text-[14px] text-ink">
          <strong>Incomplete.</strong> Could not be fully reached: {unreachable.map((s) => STEP_LABEL[s]).join(", ")}. What they would
          have shown is unknown. Run the analysis again later.
        </p>
      )}

      <div className="grid lg:grid-cols-12 gap-6">
        {/* Evidence column */}
        <section className="lg:col-span-7 space-y-4 min-w-0">
          {ann?.gene_strand === -1 && analysed && (
            <StrandExplainer ann={ann} variant={analysed} />
          )}

          {liftover && <LiftoverNote info={liftover} geneSymbol={ann?.gene_symbol} />}

          <AnimatePresence>
            {ann?.aa_substitution && (
              <EvidenceCard key="aa_sub" title={`${ann.aa_substitution.wild_type.three}${ann.aa_change?.position} → ${ann.aa_substitution.variant.three}`} status="ok" accent="teal">
                <CardNarrative jobId={id} card="aa_substitution" mode={audience} ready={!!report} />
                <AASubstitutionCard sub={ann.aa_substitution} />
              </EvidenceCard>
            )}

            {ann?.transcripts && ann.transcripts.length > 1 && (
              <EvidenceCard key="transcripts" title={`${ann.transcripts.length} transcripts annotated`} status="ok" accent="amber">
                <TranscriptTable transcripts={ann.transcripts} />
              </EvidenceCard>
            )}

            {ann && (
              <EvidenceCard key="vep" title="Variant annotation" status={steps.annotate?.status ?? "ok"} accent="oxblood">
                <KV k="gene" v={ann.gene_symbol} />
                <KV k="HGVS.c" v={ann.hgvs_c} mono />
                <KV k="HGVS.p" v={ann.hgvs_p} mono />
                <KV k="consequence" v={ann.consequence} />
                <KV k="exon" v={ann.exon} />
                <KV k="rsID" v={ann.rs_id} mono />
                <KV k="UniProt" v={ann.uniprot_accession} mono />
                <p className="mt-3 text-[13px] text-muted">
                  Also calculated, not counted: SIFT {ann.sift?.prediction?.replace(/_/g, " ") ?? "—"}, PolyPhen {ann.polyphen?.prediction?.replace(/_/g, " ") ?? "—"},
                  CADD {ann.cadd?.toFixed(1) ?? "—"}, SpliceAI {ann.spliceai?.max_delta.toFixed(2) ?? "—"}
                </p>
              </EvidenceCard>
            )}

            {gnomad && (
              <EvidenceCard key="gn" title="How common it is (gnomAD v4.1)" status={steps.gnomad?.status ?? "ok"} accent="amber">
                <CardNarrative jobId={id} card="gnomad" mode={audience} ready={!!report} />
                {gnomad.found ? (
                  <p className="mb-3 text-ink2">
                    <span className="font-display text-[26px] tracking-tight text-ink">{gnomad.ac ? percent(gnomad.af_global!) : "0"}</span>{" "}
                    of alleles · {gnomad.ac?.toLocaleString("en")} of {gnomad.an?.toLocaleString("en")} · {gnomad.homozygote_count ?? 0} {gnomad.homozygote_count === 1 ? "homozygote" : "homozygotes"}
                  </p>
                ) : <p className="mb-3">Not seen in gnomAD.</p>}
                {(gnomad.populations?.length ?? 0) > 0 ? <PopulationBarChart gnomad={gnomad} /> : gnomad.notes && <p className="text-muted">{gnomad.notes}</p>}
              </EvidenceCard>
            )}

            {clinvar && (
              <EvidenceCard key="cv" title={clinvar.accession ? `ClinVar: ${clinvar.clinical_significance ?? "no classification"}` : "ClinVar: no record of this variant"} status={steps.clinvar?.status ?? "ok"} accent="oxblood">
                <CardNarrative jobId={id} card="clinvar" mode={audience} ready={!!report && !!clinvar.accession} />
                {clinvar.accession && (
                  <p className="text-[13px] text-muted">
                    <a href={`https://www.ncbi.nlm.nih.gov/clinvar/variation/${clinvar.accession.replace(/\D/g, "")}/`} target="_blank" rel="noreferrer" className="underline hover:text-oxblood">{clinvar.accession}</a>
                    {" · "}{clinvar.review_status} {"★".repeat(clinvar.star_rating ?? 0)}
                    {clinvar.last_evaluated && ` · last evaluated ${clinvar.last_evaluated}`}
                  </p>
                )}
                {clinvar.conditions && clinvar.conditions.length > 0 && (
                  <ul className="mt-2 text-[13px] list-disc pl-4 text-ink2">
                    {clinvar.conditions.slice(0, 4).map((c) => <li key={c}>{c}</li>)}
                  </ul>
                )}
                {(clinvar.same_residue?.length ?? 0) > 0 && (
                  <div className="mt-3 text-[13px]">
                    <p className="text-muted">Other changes of the same amino acid</p>
                    <ul className="mt-1 text-ink2">
                      {clinvar.same_residue!.slice(0, 6).map((n) => <li key={n.accession}>{n.hgvs_p}: {n.clinical_significance} ({n.accession})</li>)}
                    </ul>
                  </div>
                )}
              </EvidenceCard>
            )}

            {uniprot && uniprot.name && (
              <EvidenceCard key="up" title={uniprot.name ?? uniprot.accession} status={steps.uniprot?.status ?? "ok"} accent="teal">
                <CardNarrative jobId={id} card="uniprot" mode={audience} ready={!!report} />
                {uniprot.function && <p className="italic serif-italic text-ink2 mb-2">{uniprot.function}</p>}
                {uniprot.length && <p className="text-[12px] text-muted font-mono">length {uniprot.length} aa</p>}
                {(uniprot.domains?.length ?? 0) > 0 && (
                  <div className="mt-2">
                    <p className="text-[10px] uppercase tracking-[0.2em] text-muted font-mono">domains</p>
                    <ul className="text-[13px] mt-1 space-y-0.5">
                      {uniprot.domains.slice(0, 4).map((d: any, i: number) => (
                        <li key={i} className="text-ink2"><span className="font-mono text-muted">{d.begin}–{d.end}</span> {d.description}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {interpro?.entries?.length > 0 && (
                  <div className="mt-2 text-[12px] text-muted">InterPro: {interpro.entries.slice(0, 3).map((e: any) => e.name).join(" · ")}</div>
                )}
              </EvidenceCard>
            )}

            {alphagenome && (
              <EvidenceCard key="ag" title="Gene regulation in liver cells (AlphaGenome)" status={steps.alphagenome?.status ?? "ok"} accent="teal">
                <CardNarrative jobId={id} card="alphagenome" mode={audience} ready={!!report} />
                <AlphaGenomePanel pred={alphagenome} />
              </EvidenceCard>
            )}

            {seqctx && seqctx.sequence && (
              <EvidenceCard key="seqctx" title="Local sequence around the variant" status="ok" accent="teal">
                <CardNarrative jobId={id} card="sequence_context" mode={audience} ready={!!report} />
                <SequenceContextStrip ctx={seqctx} />
              </EvidenceCard>
            )}


            {structure && (
              <EvidenceCard key="st" title="Protein structure" status={steps.structure?.status ?? "ok"} accent="oxblood">
                <CardNarrative jobId={id} card="structure" mode={audience} ready={!!report} />
                <StructureViewer
                  pdbUrl={structure.af_pdb_url ?? null}
                  position={ann?.aa_change?.position}
                  refAa={ann?.aa_change?.ref1letter}
                  altAa={ann?.aa_change?.alt1letter}
                />
                <div className="grid grid-cols-2 gap-3 mt-3">
                  <Stat label="AlphaMissense (0 to 1, higher is worse)" value={structure.alphamissense_score?.toFixed(3)} />
                  <Stat label="AlphaFold confidence at this residue" value={structure.variant_residue_plddt?.toFixed(0)} suffix={structure.variant_residue_plddt_band ? ` of 100, ${structure.variant_residue_plddt_band}` : ""} />
                </div>
                {structure.functional_site && <p className="mt-3 text-ink">Critical residue: {structure.functional_site}. <span className="text-muted">{structure.functional_site_source}</span></p>}
                {structure.domain_at_position && <p className="mt-2 text-ink2">In the domain: {structure.domain_at_position}</p>}
                {structure.numbering_mismatch && <p className="mt-2 text-coral">The transcript and the UniProt sequence are numbered differently here, so positions in the protein were not used.</p>}
              </EvidenceCard>
            )}

            {literature.length > 0 && (
              <EvidenceCard key="lit" title={`Papers (${ev?.literature?.length ?? steps.literature?.data?.count ?? literature.length})`} status={steps.literature?.status ?? "ok"} accent="leaf">
                <CardNarrative jobId={id} card="literature" mode={audience} ready={!!report} />
                <LiteratureList hits={literature} />
              </EvidenceCard>
            )}

            {liver && liver.in_panel && (
              <EvidenceCard key="lc" title="Liver expression and pathways" status={steps.liver_context?.status ?? "ok"} accent="teal">
                <CardNarrative jobId={id} card="liver_context" mode={audience} ready={!!report} />
                <Stat label="Expression in liver (GTEx, median TPM)" value={liver.gtex_liver_tpm?.toFixed(1)} />
                {liver.reactome_pathways && liver.reactome_pathways.length > 0 && (
                  <div className="mt-3">
                    <p className="text-[10px] uppercase tracking-[0.2em] text-muted font-mono">Reactome</p>
                    <ul className="text-[12px] text-ink2 mt-1">
                      {liver.reactome_pathways.slice(0, 4).map((p) => <li key={p}>· {p}</li>)}
                    </ul>
                  </div>
                )}
              </EvidenceCard>
            )}

            {liver && liver.disease_spectrum && liver.disease_spectrum.length > 0 && (
              <EvidenceCard key="ds" title="Phenotypes caused by this gene" status="ok" accent="oxblood">
                <CardNarrative jobId={id} card="disease_spectrum" mode={audience} ready={!!report} />
                <DiseaseSpectrumTable spectrum={liver.disease_spectrum} gene={ann?.gene_symbol} />
              </EvidenceCard>
            )}
          </AnimatePresence>
        </section>

        {/* Result first on a phone, beside the evidence on a wide screen */}
        <aside className="order-first lg:order-none lg:col-span-5 space-y-4 min-w-0 lg:sticky lg:top-4 lg:self-start lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto pr-1">
          <VerdictCard acmg={acmg} jobId={id} ready={!!report} failed={!!report && !acmg} />
          {acmg && (
            <div className="rounded-2xl bg-surface border hairline shadow-card p-5"><AcmgChecklist acmg={acmg} /></div>
          )}
          <AudienceToggle mode={audience} onChange={setAudience} />
          <ReasoningPane
            markdown={reasoning} thinking={thinking} jobId={id} audience={audience} ready={!!report}
            error={report?.synthesis_error ?? steps.synthesis?.error} stopped={!!report}
          />
          <ChatComposer jobId={id} ready={!!report} audience={audience} />
        </aside>
      </div>
    </main>
  );
}

function short(name?: string | null) {
  return name?.split(":").pop();
}

function KV({ k, v, mono = false }: { k: string; v?: string | null; mono?: boolean }) {
  return (
    <div className="flex items-baseline gap-3 text-[14px] py-0.5">
      <span className="text-muted w-[96px] shrink-0">{k}</span>
      <span className={"text-ink break-all " + (mono ? "font-mono text-[13px]" : "")}>{v?.replace(/_/g, mono ? "_" : " ") ?? "—"}</span>
    </div>
  );
}

function Stat({ label, value, suffix = "" }: { label: string; value?: string | null; suffix?: string }) {
  return (
    <div className="rounded-lg bg-bg/40 px-3 py-2">
      <div className="text-[12px] text-muted">{label}</div>
      <div className="font-display text-[18px] text-ink mt-0.5">{value ? value + suffix : "—"}</div>
    </div>
  );
}
