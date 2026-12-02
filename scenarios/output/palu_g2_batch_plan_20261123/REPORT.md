# Palu G2 batch plan — INTERNAL

(a) Attribution handed to verified 03 — IP & Security; status NOT RUN until response and review. Other stage A records remain as documented in output/palu_g2_stage_A_20261123/REPORT.md. Area/version/rights open; no geotechnical conclusions.

(b) NOT RUN: no OHSOME_API_KEY in agent process, remaining quota unknown. Spec constructed from decisions; 4 filters × count and extraction = 8 data requests, clip=true only for extractions. Need independently verify remaining quota >=8 before request, and log original quota/reset. Unknown quota is not sufficient. Do not launch partial batch. Prior outputs health metadata returned quota=0; they do not establish current quota. No new request was made.

(c)–(g) NOT RUN for this workflow: ordered after full batch; previous diagnostic outputs are preliminary and not replacements. Previous exploratory (c): 645 candidate pixels, median abs difference .616m, but treeless status not independently verified; (d) 1467 buildings, only69 per-building ring comparisons; (e) existing 170 disputed pixels, JRC is not independent; (f) 0 verified GEER geometries; (g) 530 sigma gaps, 27 hypothetical land, 1 cell touches building; global tile boundaries not verified. No new calculations asserted.

Open user decisions: 6b practice not decided; median threshold 2m and sigma threshold >5m on at most20% already accepted and must not be reset; coastal disagreement acceptance threshold not set. Internal use only; W0 unchanged; no combined mask applied, no G3, no publication.

2026-11-23: пользователь разрешил использование ключа. Ключ найден в переменной User Windows; значение не выводилось и не записывалось. Один разрешённый служебный GET /health для предварительной проверки: HTTP 200, x-ratelimit-limit=0, remaining=0, reset=0; область применения этих заголовков к endpoints извлечения не подтверждена. Остаток >=8 не доказан, поэтому 0 из 8 запросов партии выполнены. См. quota_preflight_20261123.json.
