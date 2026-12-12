# Benchmark results

Runner: `Python 3.11.18`; 19 behavioural fixtures + 2 realistic scripts (syntax only).

| tool | valid Python 3 | behaves like Python 2 | total time (s) |
|---|---|---|---|
| pyporter --flag-only | 21/21 | 16/19 | 3.3 |
| pyporter | 21/21 | 19/19 | 3.1 |
| 2to3 | 19/21 | 7/19 | 2.5 |
| futurize | 19/21 | 8/19 | 2.7 |
| modernize | 19/21 | 5/19 | 2.5 |

## Per fixture (parses / behaves like Python 2)

| fixture | pyporter --flag-only | pyporter | 2to3 | futurize | modernize |
|---|---|---|---|---|---|
| 01_print | yes / yes | yes / yes | yes / yes | yes / yes | yes / yes |
| 02_division | yes / NO | yes / yes | yes / NO | yes / NO | yes / NO |
| 03_dicts | yes / yes | yes / yes | yes / yes | yes / yes | yes / NO |
| 04_exceptions | yes / yes | yes / yes | yes / yes | yes / yes | yes / yes |
| 05_strings | yes / yes | yes / yes | NO / NO | NO / NO | NO / NO |
| 06_iterators | yes / yes | yes / yes | yes / yes | yes / yes | yes / NO |
| 07_numbers | yes / yes | yes / yes | yes / yes | yes / yes | yes / yes |
| 08_cmp_sort | yes / yes | yes / yes | yes / NO | yes / NO | yes / NO |
| 09_stdlib | yes / yes | yes / yes | yes / NO | yes / NO | yes / NO |
| 10_classes | yes / NO | yes / yes | yes / NO | yes / NO | yes / NO |
| 11_bytes_exploit | yes / yes | yes / yes | yes / NO | yes / NO | yes / NO |
| 12_exec_misc | yes / yes | yes / yes | yes / NO | yes / yes | yes / NO |
| 13_future | yes / yes | yes / yes | yes / yes | yes / yes | yes / yes |
| 14_tabs | yes / yes | yes / yes | NO / NO | NO / NO | NO / NO |
| 15_string_module | yes / yes | yes / yes | yes / NO | yes / NO | yes / NO |
| 16_sets_exceptions | yes / yes | yes / yes | yes / NO | yes / NO | yes / NO |
| 17_codecs | yes / yes | yes / yes | yes / NO | yes / NO | yes / NO |
| 18_misc_builtins | yes / NO | yes / yes | yes / NO | yes / NO | yes / NO |
| 19_unicode_literals | yes / yes | yes / yes | yes / yes | yes / yes | yes / yes |
| bof_exploit | yes / n/a | yes / n/a | yes / n/a | yes / n/a | yes / n/a |
| web_exploit | yes / n/a | yes / n/a | yes / n/a | yes / n/a | yes / n/a |

## Review flags (22 hazardous + 27 safe labelled snippets, `bench/corpus/v1/review_flags.jsonl`)

Snippet level: did the tool tell you to look at a snippet that needs review, and stay quiet on one that doesn't?
Baselines count any `RefactoringTool: Line N:` warning as a flag.

| tool | precision | recall | F1 | false-positive rate | category F1 |
|---|---|---|---|---|---|
| pyporter --flag-only | 0.952 | 0.909 | 0.930 | 0.037 | 0.930 |
| 2to3 | 1.000 | 0.045 | 0.087 | 0.000 | n/a (no categories) |
| futurize | 1.000 | 0.045 | 0.087 | 0.000 | n/a (no categories) |
| modernize | 1.000 | 0.045 | 0.087 | 0.000 | n/a (no categories) |

pyporter --flag-only misses: http-body-split, high-bytes-literal-text; false alarms: dunder-div

## Throughput (210 files, 3670 lines, one directory-mode run per tool)

| tool | seconds | files/s | lines/s | MB/s |
|---|---|---|---|---|
| pyporter --flag-only | 13.4 | 15.6 | 273 | 0.007 |
| pyporter | 13.0 | 16.1 | 282 | 0.007 |
| 2to3 | 0.9 | 240.3 | 4200 | 0.105 |
| futurize | 1.3 | 160.4 | 2803 | 0.070 |
| modernize | 0.8 | 259.8 | 4540 | 0.114 |
