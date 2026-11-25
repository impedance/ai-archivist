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
