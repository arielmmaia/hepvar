# HepVar

**Collects, scores and explains the public evidence on a rare variant in a liver gene.**

[![Checks](https://github.com/arielmmaia/hepvar/actions/workflows/checks.yml/badge.svg)](https://github.com/arielmmaia/hepvar/actions/workflows/checks.yml)
[![License: PolyForm Noncommercial](https://img.shields.io/badge/License-PolyForm%20Noncommercial-blue.svg)](LICENSE)

> A hepatologist receives a Brazilian patient's exome with a missense variant in *ABCB4*. The lab calls it *Variant of Uncertain Significance.* Square one.
>
> HepVar is the workflow you would otherwise run by hand to fix that — automated, auditable, and reframable for clinicians and patients without changing a single number underneath.

---

## Why HepVar exists

Five years ago, someone close to the project was misdiagnosed with autoimmune hepatitis and put on lifelong immunosuppressants that never fully resolved the problem. After four specialists and years of side effects, a fifth finally suspected a rare genetic liver disease and ordered a genetic test. It came back with a missense variant in `ABCB4` — and a verdict from the lab that said *"we don't know."*

That answer came back not because the variant was harmless, but because most of the world's variant databases were curated from European-ancestry cohorts, and patients with Brazilian, Latin-American, or African ancestry are systematically under-represented. The signal was there — just scattered across functional studies, protein-structure predictions, regulatory tracks of liver-cell genome models, and case reports in non-English journals. Reconstructing it took my wife (a geneticist) and me (PhD, molecular biology) **weeks of manual bioinformatics work**. After it was assembled, the diagnosis flipped, the treatment changed, and the patient's symptoms resolved in a month.

**Most families do not have two molecular-biology researchers at home. Most clinicians do not have hours to chase scattered genetic evidence.** HepVar is that workflow — automated.

---

## What HepVar does

![A HepVar report for ATP7B p.His1069Gln: Likely Pathogenic with 6 points, in agreement with ClinVar](docs/report.jpg)

You enter a variant as it appears in a VCF file: genome build, chromosome, position, reference and alternate base. HepVar then:

1. **Checks it.** The reference base must match the genome. If it looks copied from the c. notation of a gene on the reverse strand, HepVar says so and suggests the genomic change. GRCh37 positions are converted to GRCh38.
2. **Collects evidence** from the databases below, all at the same time. A database that does not answer is named in the report. It is never treated as "nothing found".
3. **Scores it** with the ACMG/AMP criteria, using fixed rules in code, not the language model.
4. **Compares the score with ClinVar** and shows the two side by side.
5. **Explains it** with Claude, for a geneticist, a clinician or a patient. The model receives the finished classification and may not change it. You can ask follow-up questions and download a PDF.

| Evidence | Source |
|---|---|
| Gene, transcript, protein change, splicing (SpliceAI), CADD | Ensembl VEP |
| Frequency in each population, with the number of alleles sequenced | gnomAD v4.1 |
| Existing classifications of this variant and of the same amino acid | ClinVar |
| Function, domains, binding sites | UniProt, InterPro |
| Structure and predicted effect of the change | AlphaFold DB, AlphaMissense |
| Expression in liver, pathways | GTEx, Reactome, KEGG |
| Papers in English, Portuguese, Spanish, Italian and French | PubMed, Europe PMC |
| Gene regulation in liver cells (optional, research use only, not counted) | AlphaGenome |
| Diseases, inheritance and phenotypes of 50 liver genes | HepVar's own [gene panel](backend/data/gene_panel.json) |

## Read this before you trust a result

- **HepVar sees public data only.** Many ACMG criteria need the patient or the family: phenotype, segregation, the second variant in a recessive disease, whether the variant is new. HepVar lists these questions and does not guess the answers.
- **It will therefore often say "uncertain" when an expert would not.** Even well-known disease variants can score as uncertain on public evidence alone. Where a well-reviewed ClinVar record differs from HepVar, rely on ClinVar.
- **ClinVar is compared, not counted.** Adding its verdict to the score would count the same evidence twice ([Biesecker & Harrison 2018](https://doi.org/10.1038/gim.2018.42)).
- **Papers are found by keyword.** They never add points. A person has to read them first.
- **Some thresholds are HepVar's own.** ClinGen leaves the frequency limits for BS1 and PM2 to expert panels for each gene, and gives no coverage limit for PM2. The values used here, and the gene panel, have not been reviewed by a clinical geneticist.

## How the score works

Each criterion adds or removes points, following [Tavtigian 2020](https://doi.org/10.1002/humu.24088): 10 or more is Pathogenic, 6 to 9 Likely Pathogenic, 0 to 5 Uncertain, −1 to −6 Likely Benign, −7 or less Benign. At −1, HepVar also asks for two separate benign criteria, because one weak prediction is thin ground for reassurance. The rules, with their citations, are in [`backend/pipeline/acmg.py`](backend/pipeline/acmg.py).

| Question | Criteria | Based on |
|---|---|---|
| Does it destroy the protein, in a gene where that causes disease? | PVS1 | [Abou Tayoun 2018](https://doi.org/10.1002/humu.23626), with the exon lengths from Ensembl |
| Is the same amino acid change, or another one at that position, already known to be pathogenic? | PS1, PM5 | ClinVar records with two or more stars |
| Does it hit a residue with a proven function? | PM1 | UniProt and [cited experiments](backend/data/functional_residues.json) |
| How common is it? | BA1, BS1, PM2 | gnomAD, including how well the position was sequenced; [exceptions from Ghosh 2018](https://doi.org/10.1002/humu.23642) |
| What do calibrated predictors say? | PP3, BP4, BP7 | AlphaMissense, [calibrated by Bergquist 2025](https://doi.org/10.1016/j.gim.2025.101402); SpliceAI, [Walker 2023](https://doi.org/10.1016/j.ajhg.2023.06.002) |

**Example.** `chr7:87408188 T>C` is ABCB4 p.Tyr1043Cys. The change removes a tyrosine that holds ATP in place (PM1, 2 points), AlphaMissense predicts damage (PP3, 2 points), and only one of 1.46 million alleles in gnomAD carries it (PM2, 1 point). That makes 5 points: uncertain, one point short of Likely Pathogenic. A phenotype that points to this gene, or a relative with the same disease and the same variant, could add the missing point.

### How often is it right?

For this test, 60 pathogenic and 60 benign variants were drawn at random from ClinVar, in the panel genes, where at least two laboratories agree. HepVar scored them without using their own ClinVar record (23 December 2026):

| ClinVar says | Pathogenic or Likely Pathogenic | Uncertain | Benign or Likely Benign |
|---|---|---|---|
| Pathogenic (60) | 36 | 24 | **0** |
| Benign (60) | **0** | 15 | 45 |

No variant ended on the wrong side. The weak spot is missense: of the 18 pathogenic missense variants, HepVar reached a firm answer for one. Public data rarely settle a missense variant without evidence from the patient. The sample is small, most of the benign variants in it are silent or intronic, and other laboratories' records of the same amino acid do count. Some rules were adjusted after an earlier sample; these numbers come from a new one. The [variants](evidence/benchmark/clinvar_sample.csv) and the [script](backend/scripts/benchmark.py) are in the repository.

## Install and run

You need Python 3.11 or newer and Node.js 20.9 or newer. The PDF export also needs the Pango library ([installation](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#installation)).

```bash
git clone https://github.com/arielmmaia/hepvar.git
cd hepvar
python3 -m venv .venv
source .venv/bin/activate
pip install -e backend
uvicorn backend.api.main:app --port 8000
```

In a second terminal:

```bash
cd hepvar/frontend
npm install
npm run build
npm start
```

Open http://localhost:3000. The first page helps you add your keys and saves them in `.env`:

| Key | Needed? | What it adds |
|---|---|---|
| [Anthropic](https://platform.claude.com/settings/keys) | For the explanation and the chat; paid by use | Without it you still get the evidence, the score and the PDF |
| [NCBI](https://account.ncbi.nlm.nih.gov/settings/) | Optional, free | Faster PubMed and ClinVar lookups |
| [AlphaGenome](https://alphagenome.google/api) | Optional, free for non-commercial research | Gene-regulation predictions. Also run `pip install -e "backend[alphagenome]"` |

**Run it on your own computer only.** HepVar has no login. Anyone who can reach the server can use your keys and replace them.

### What leaves your computer

The variant is sent to the public databases above. The evidence and your questions are sent to Anthropic when you use the explanation or the chat. Do not type names or other data that identify a patient. Reports stay in memory until you stop the server; database answers are cached in `.cache/` for a week.

### Without internet

`HEPVAR_DEMO_MODE=1 uvicorn backend.api.main:app --port 8000` answers from the saved responses in `evidence/fixtures/` for the example variants. The explanation still needs a connection to Anthropic.

For tests, settings and how to refresh the saved responses, see [`RUNBOOK.md`](RUNBOOK.md).

## How it is built

```
browser (Next.js) ──► FastAPI
                        │  check the variant, convert the build
                        ▼
                      Ensembl VEP ──► gene, transcript, protein change
                        ▼
                      all other sources, in parallel
                        ▼
                      backend/pipeline/acmg.py   classification by fixed rules
                        ▼
                      Claude   explanation, chat, rewrites for each reader
```

Progress, explanation and chat arrive as server-sent events. The evidence is cached in the prompt, so follow-up questions cost less.

## Citations

- **ACMG/AMP criteria.** Richards S, et al. Genet Med. 2015;17(5):405–424. [doi](https://doi.org/10.1038/gim.2015.30)
- **Points system.** Tavtigian SV, et al. Hum Mutat. 2020;41(10):1734–1737. [doi](https://doi.org/10.1002/humu.24088)
- **AlphaFold.** Jumper J, et al. Nature. 2021;596:583–589. [doi](https://doi.org/10.1038/s41586-021-03819-2)
- **AlphaMissense.** Cheng J, et al. Science. 2023;381:eadg7492. [doi](https://doi.org/10.1126/science.adg7492)
- **gnomAD v4.** Chen S, et al. Nature. 2024;625:92–100. [doi](https://doi.org/10.1038/s41586-023-06045-0)
- **Ensembl VEP.** McLaren W, et al. Genome Biol. 2016;17:122. [doi](https://doi.org/10.1186/s13059-016-0974-4)
- **ATP-binding tyrosine.** Kim IW, et al. Biochemistry. 2006;45(24):7605–7616. [doi](https://doi.org/10.1021/bi060308o)
- **ABCB4 and gallstones.** Rosmorduc O, Hermelin B, Poupon R. Gastroenterology. 2001;120(6):1459–1467. [doi](https://doi.org/10.1053/gast.2001.23947)

## Author and licence

**Ariel Maia**, postdoctoral researcher, PhD in Cellular and Molecular Biology
CPBMF / INCT-TB, Pontifical Catholic University of Rio Grande do Sul (PUCRS), Porto Alegre, Brazil · [@arielmmaia](https://github.com/arielmmaia)

First built solo for the Cerebral Valley "Built with Opus 4.7" hackathon, April 2026. Free for non-commercial use under [PolyForm Noncommercial 1.0.0](LICENSE).

> **Disclaimer.** HepVar is a research and educational tool. It is not a medical device, does not give a diagnosis and does not replace professional judgement. Any classification it produces is a hypothesis that a qualified geneticist or clinician must confirm.
