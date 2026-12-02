# Benchmark results

Runner: `Python 3.11.18`; 19 behavioural fixtures + 2 realistic scripts (syntax only).

| tool | valid Python 3 | behaves like Python 2 | total time (s) |
|---|---|---|---|
| pyporter | 21/21 | 16/19 | 3.3 |
| pyporter --safe | 21/21 | 19/19 | 3.1 |
| 2to3 | 19/21 | 7/19 | 2.7 |
| futurize | 19/21 | 8/19 | 3.4 |
| modernize | 19/21 | 5/19 | 2.6 |

## Per fixture (parses / behaves like Python 2)

| fixture | pyporter | pyporter --safe | 2to3 | futurize | modernize |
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
