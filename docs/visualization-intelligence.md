# Visualization intelligence enhancement

## Pre-implementation inspection

The existing engine streams EDA eligibility rules directly into Plotly rendering.
It considers missingness, numeric histograms and boxes, categorical counts,
strong Pearson pairs, then native datetime/numeric lines. Selection is first-fit.
Histograms and boxes share ten slots, so five numeric columns consume that budget.
There is no intent coverage pass, grouped comparison, composition, heatmap, or
cumulative view. Correlation candidates require the existing 0.7 threshold.
Native datetimes require a numeric measure; year representations are not recognized.

The primary CSV-specific bottleneck is deliberate loss-minimizing ingestion:
numeric strings remain text, ISO strings remain datetime candidates, and empty
strings remain values. EDA does not implicitly convert them. Changing ingestion
would change profiling, cleaning, quality, and Ask semantics. This enhancement
must preserve that contract and disclose any temporary temporal interpretation.

Integration inspection: insights accept existing chart evidence; report composition
consumes visualization artifacts without recomputation. Dashboards persist opaque
chart IDs and validate them against regenerated artifacts. Ask uses the shared
ChartType enum and matches existing artifacts, with ambiguity handling. The frontend
renders server Plotly JSON using a cloned object and lazy chart cards. PDF export
uses a closed Pydantic trace vocabulary and Matplotlib, requiring explicit new
validators and drawing branches. Existing chart IDs must remain stable when the
analytical meaning is unchanged; new aggregates require distinct identities.

## Implementation plan

Retain the existing engines and renderer. Collect bounded metadata candidates,
annotate analytical intent and evidence-based scores, canonicalize equivalents,
reserve available intent coverage, then render selected candidates only. Preserve
existing options and add one typed intelligence configuration object. Expand the
closed Plotly/PDF vocabulary to pie, donut, area, and correlation heatmap. Reuse
EDA numeric statistics and correlations; compute grouped summaries only for
selected candidates. Add generic bounded year detection without source mutation.

Regression checks must distinguish a deliberately changed selection policy from
unchanged statistical, ingestion, identity, sampling, and security contracts.
The existing Phase 14 baseline is historical evidence, not a target to overwrite.

## Implemented selection policy

The `intelligence-v1` artifact extends ChartSpec with intent, selection score, and
selection rationale; old `phase7-v1` artifacts still validate. Intents are
composition, comparison, distribution, relationship, correlation, trend,
cumulative_change, missingness, outlier_analysis, and ranking.

Candidates are metadata only. A bounded reservoir retains at most 100 candidates.
When full, it evicts the weakest item from the most represented intent, with
stable lexical tie-breaking. Selection takes the best candidate for each eligible
target intent, then repeats coverage rounds until chart/family limits apply.
Plotly figures are constructed only for candidates that fit those limits.
Rendering can still reject a candidate with insufficient paired/group observations.
Targets never manufacture data or guarantee a chart when eligibility fails.

Score = 50 for semantic eligibility + min(10, observations / 10) + analytical
evidence. Relationship evidence contributes 20 × absolute Pearson correlation;
box evidence contributes min(15, 3 × absolute skewness), plus 5 for existing IQR
outliers. Histogram/group evidence uses capped skewness and outlier evidence;
additive sums gain 4. Temporal/matrix candidates gain 12, existing observation
lines another 2, and missingness gains 15. Composition rewards small category
counts and sufficient coverage, penalizing dominance and missing observations.
Every chart records these score components. Within relationship coverage rounds,
each reused column incurs a 10-point ordering penalty; repeated comparison
dimensions incur 2 points. These penalties affect ordering, not statistical truth.

| Type | Eligibility and meaning |
|---|---|
| Histogram | Varying finite numeric observations; existing bounded equal-width bins. |
| Box | Existing EDA quartiles and full min/max whiskers; skew/outlier evidence raises priority. Extremes are not classified as errors. |
| Bar | Existing ranked category counts, or selected category/numeric aggregates with at least three finite observations per displayed group. |
| Pie / donut | Complete summaries of 2–6 repeated categories, at least three observations, uniqueness below 0.9, dominance below 90%; no truncated/colliding labels. One configured style, never both. |
| Scatter | Existing strong Pearson pairs, absolute r ≥ 0.7 and sufficient paired data; identical columns and reversed pairs are excluded. |
| Line | Existing native datetime/numeric observation view, or repeated calendar-period record counts. Stable chronological ordering. |
| Area | Cumulative record counts, or cumulative sums of nonnegative additive measures. Never a duplicate fill of the ordinary line view. |
| Correlation heatmap | At least three eligible numeric variables, selected from the existing EDA matrix; null cells remain unavailable. |
| Missingness bar | Existing observed missing counts, ordered by significance; omitted when none exist. |

Group operations use means by default, medians for absolute skewness ≥ 1, and
sums only with nonnegative data plus secondary additive name context (sales,
revenue, quantity, units, volume, amount, cost), excluding rate/ratio/price/average
contexts. Renamed numeric variables still support means/medians; names do not
establish numeric eligibility. One aggregate is selected per category/measure.
Ranking ties use original category strings; escaped/truncated display labels do
not merge bars. Grouped summaries run only when the candidate is rendered.

Repeated integral values from 1800 through 2200, with 2–100 distinct values and
uniqueness below 0.9, are calendar-year candidates. This is an explicit heuristic,
not a claim about business meaning. These dimensions receive temporal views and
are excluded from numeric distributions and the heatmap. Boolean dtypes and
binary 0/1 encodings do not receive numeric distributions.

Canonical identity includes chart family, columns, and aggregation. Scatter
columns are unordered; pie/donut share a canonical family. Legacy chart hashes
are unchanged for unchanged analytical views; new aggregates include their
operation in the hash. A frequency bar and composition chart can coexist because
one supports exact ranked counts and the other proportions; the composition
style itself is never duplicated. Observation lines and cumulative areas have
different, explicitly labelled meanings.

## CSV plotting interpretation and analytical provenance

Ingestion, profile semantic types, quality scoring, cleaning decisions, and Ask
numeric aggregation retain their original semantics. EDA now passes through a
bounded-compatible numeric-text hint from the existing profiler. Visualization
can build a temporary plotting projection for those hints: strict decimal syntax,
no leading-zero codes, whitespace, separators, currency, expressions, nonfinite
values, or magnitudes above 2^53. All non-null values must parse. Unambiguous ISO
date candidates can similarly be projected to UTC timestamps. Source arrays and
the caller's EDA artifact are unchanged; affected charts disclose the projection.
Blank CSV fields remain empty strings, not silently invented missing values.

For native data the engine reuses existing EDA statistics and correlations. Only
when text projection is necessary does it run supplemental EDA on the bounded
selected numeric/date subset. It reuses the existing EDA implementation rather
than inventing a second statistical convention. Report composition and insight
narratives never recalculate these charts. No LLM participates in selection.

## Bounds and complexity

Defaults: 20 output charts, 100 retained candidates; 10 histogram/box slots shared,
with at most 3 boxes; 10 categorical charts total, including at most 4 aggregate
bars; 3 composition charts; 10 scatter and 10 line charts; 2 areas; one heatmap;
one missingness overview. The heatmap shows at most 12 variables (hard maximum
30). Scatter eligibility examines at most 100 ranked pairs; EDA's correlation
column cap remains 100. Scatter/line/area coordinates use deterministic evenly
spaced positional selection, normally at most 5,000 points. Categories show at
most 10 entries; missingness shows at most 30 columns. Existing upper validation
bounds remain available for explicit configuration.

Use existing `VISUALIZATION_*` controls plus one JSON
`VISUALIZATION_INTELLIGENCE` object (see `.env.example`). It validates candidate,
family, composition, heatmap, pair, enablement, text-projection, and intent-target
settings. No external providers or additional packages are required.

For R rows, C columns, bounded P pairs, bounded K candidates, and bounded G selected
group charts: metadata inspection is linear in existing EDA entries plus bounded
pair sorting; year/binary/pair checks cost O(R × (C + P)). The reservoir costs
O(K) memory with small bounded sorting work. Selected groups cost O(G × R), and
temporal ordering O(R log R). Heatmap extraction is O(H²), H ≤ 30. Supplemental
projection/EDA is bounded to at most 100 columns and retains EDA's bounded pair
work. No all-row pairwise operation or deep full-frame copy is introduced.

## Integration and examples

The visualization grid remains lazy and expandable, with intent badges and an
analytical-perspective filter. Dashboard configuration remains unchanged. The
static PDF adapter explicitly validates pie, donut, filled scatter-area, and
matrix traces; it rejects extra trace keys and unsupported structures. Existing
PDF page/byte/time limits remain active. Ask adds chart-type aliases to the existing
visualization lookup grammar; the DSL operation set is unchanged.

Actual selected mappings are recorded in
[`visualization-intelligence-examples.json`](visualization-intelligence-examples.json).
The employee example includes gender/education composition, department salary
comparison, salary/age/experience distributions, joining-year counts and cumulative
records, numeric relationships, a heatmap, and observed missingness. The student
example includes gender/education composition, score distributions, study-hours
versus math-score relationships, and a heatmap. Sales includes category/region
sales sums, sales over time, cumulative sales, sales/profit relationships, and a
heatmap. All three are also tested after column renaming; additive-name hints
fall back to generic means/medians rather than hard-coded domain rules.

## Evaluation and intentional limitations

Phase 14 already exists in this repository and remains operational. Evaluation
version 1.1 explicitly adds the clean numeric heatmap to its expected chart set.
The original v1.0 baseline and manifests are preserved under `baselines/v1.0.json`
and `history/v1.0/`. Legacy numeric family-limit tests disable the new families to
continue testing their original budget contract; PDF type coverage explicitly
includes the new eligible types. No statistical oracle was relaxed.

Separate month/year columns, ambiguous dates, locale-formatted numeric text,
mixed dirty numeric strings, arbitrary category codes, business-semantic certainty,
causal relationships, and forecast lines are intentionally unsupported. Native
observation lines preserve repeated timestamps and disclose their source ordering.
Missing temporal periods are not filled with invented zeros. Cumulative records
are not active headcount. Selection may omit eligible views when bounded; users
can tune the typed limits without introducing arbitrary chart specifications.

## Verification completed

The final full backend suite passed 817 tests with coverage enabled. Ruff and
Python formatting passed (157 files); mypy passed (128 files). Frontend tests
passed 144 checks, with lint, typecheck, formatting, and the production build
passing. The production build was restored to the normal localhost:8000 API
target after isolated browser testing.

Fourteen CSV/XLSX integration cases cover employee, student, sales, simple,
missing-value, wide numeric, and high-cardinality data. Rich examples exercise
dashboard save/reopen, static PDF export, reports, insights, Ask heatmap lookup,
and deterministic replay. Eighteen browser workflows passed: 15 existing
workflows and three new-family workflows across desktop, tablet, and mobile.
The latter verify filtering, actual Plotly rendering, dashboard save/reopen,
and PDF download for donut, area, and heatmap. Pie uses the same validated
composition trace with zero hole and has dedicated backend/frontend tests.

Evaluation 1.1 passed all 2,625 checks, including the performance suite. Exact
coverage figures and verification counts are recorded in
[`visualization-intelligence-verification.json`](visualization-intelligence-verification.json).
Existing FastAPI/Starlette deprecation warnings remain; no verification failed.
