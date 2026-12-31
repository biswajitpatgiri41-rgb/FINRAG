# FINRAG Free Cloudflare Test Report

## Passed

| Area                       | Evidence                                                                        |
| -------------------------- | ------------------------------------------------------------------------------- |
| D1 migration               | 11 tables validated in SQLite; `0001_init.sql` applied remotely                 |
| D1 live writes             | Registration, login, workspace, document, chunk, and conversation writes passed |
| Authentication             | Registration, login, CSRF, and session cookies passed                           |
| Vectorize                  | Live 384-dimension index and 2-vector upsert passed                             |
| Workers AI                 | Live model probe passed in 588 ms                                               |
| Research                   | Live cited answer: revenue FY2025 = INR 650 crore                               |
| Node audit                 | `pnpm audit --prod`: no known vulnerabilities                                   |
| Python audit               | `pip-audit`: no known vulnerabilities after dependency relock                   |
| Python suite               | 216 passed, 2 skipped, 4 warnings                                               |
| Report tests               | 9 passed                                                                        |
| Frontend lint              | Passed                                                                          |
| Frontend typecheck         | Passed                                                                          |
| Frontend normal build      | Passed                                                                          |
| Worker typecheck           | Passed                                                                          |
| Workers Build              | Linux build and first frontend deployment succeeded                             |
| Browser registration       | Passed through the live deployed UI                                             |
| Browser login              | Passed through the live deployed UI                                             |
| Browser workspace creation | Passed through the live deployed UI                                             |
| Final GitHub CI            | Web and Python jobs passed for commit `1866a57`                                 |

## Blocked or not verified

- Latest frontend commit browser acceptance via Workers Builds.
- Browser PDF/Tesseract/Excel/Word extraction on a real scanned annual report.
- Real browser PDF/DOCX/XLSX download acceptance.
- MCP two-client interoperability.
- R2 upload/download and R2 outage behavior.
- D1 backup and restore rehearsal.
- Queue retry/dead-letter tests.
- Large-document and concurrent-load performance.
