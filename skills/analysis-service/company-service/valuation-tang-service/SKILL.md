---
name: company-tang-indicators
description: Interpret company financial indicators using the existing Tang financial screening framework and market-specific statement mappings.
---

# Tang Financial Indicators

Mirrors `mcp-server/analysis-service/company-service/valuation-tang-service`.
Use `tang-indicator.md` for a single indicator or `tang-overall.md` for the overall review;
append `tang-standards.md` as the evaluation rubric.
Existing REST interface remains `/api/analysis/tang/analyses`; database records are unchanged.
Missing statement items remain unknown, never zero. Interpret computed results, not invented metrics.
