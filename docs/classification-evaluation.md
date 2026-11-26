# Classification evaluation

The current classifier has not met a production-quality acceptance threshold.
The following measurements are development-set results and must not be read as
held-out accuracy.

## Eight-document synthetic demo set

The set contains eight synthetic documents with previously corrected folder
labels: three `contracts`, two `projects`, and three `finance`. No document
content or identifiers are retained here.

| Variant | Correct folders | Model responses | Interpretation |
| --- | ---: | ---: | --- |
| Existing Qwen prompt | 3/8 | 8/8 in the earlier recorded run | Baseline; a later repeat was interrupted by two API errors and is not paired with the next result. |
| Same Qwen model with category descriptions and ambiguity rules | 5/8 | 7/8; two responses raised metadata validation warnings | Preliminary improvement only; not a paired comparison. |
| Simple deterministic document-type rules | 8/8 | 8/8 | Development set only; likely overfit and not suitable as evidence of general accuracy. |
| OpenJev / Laya through Codiv | Not run | — | Provider credentials were unavailable in the local environment. |
| Combined generator and decision model | Not run | — | No independent component benefit has been established. |

For the prompt variant, one failed request was not counted as a correct label.
The reported 3.48-second median is classifier-call latency for the seven
responses only; it excludes extraction and archiving. These results do not
establish the target of 80% accuracy. That requires at least ten independent,
human-confirmed documents and a held-out evaluation set.

Real documents must remain local unless their owner explicitly authorizes
external processing. Any benchmark intended for comparison must use the same
label definitions, preserve model and prompt versions, and report failed or
invalid responses separately from accuracy.

## Six owner-labeled document calibration set

On 2026-11-26, six owner-provided documents were classified with
`qwen3.6-35b-a3b-noreason`, after the owner authorized external processing of
this set. Only aggregate results are retained; document identifiers, text,
and evidence excerpts are omitted. Model outputs used the existing five
category IDs, with the owner-confirmed labels mapped to those folders.

| Variant | Correct folder | Responses | Validation warnings | API failures |
| --- | ---: | ---: | ---: | ---: |
| Existing prompt and category descriptions | 2/6 | 4/6 | 3 total | 2 |
| Expanded category boundaries and ambiguity rules | 6/6 | 6/6 | 5 total | 0 |

The expanded prompt was written using feedback from this same set, so its
6/6 result is calibration evidence, not held-out accuracy. The warnings also
mean that a correct folder alone does not establish valid metadata or
trustworthy evidence. The set contains only six documents and does not meet
the minimum ten-example held-out acceptance threshold. The expanded variant's
median classifier-call latency was 6.22 seconds; this excludes extraction and
archiving.
