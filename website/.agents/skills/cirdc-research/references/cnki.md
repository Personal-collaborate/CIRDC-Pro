# CNKI thesis access (Skill 1.4.0)

CNKI is optional. Discover it through `capabilities.sources.cnki.enabled`.
All operations below read the configured local catalog/cache. They never collect,
convert, bypass access controls, or submit acquisition work. Missing resources
remain explicitly missing. Synthetic bundles do not establish the quality of
real long thesis conversions.

| MCP tool | HTTP GET under `/api/cnki` | Helper command |
| --- | --- | --- |
| `search_cnki` | `/papers?q=...` | `cnki-search` |
| `resolve_cnki` | `/resolve?id=...` | `cnki-resolve` |
| `get_cnki_paper` | `/papers/{paper_id}` | `cnki-paper` |
| `get_cnki_advisors` | `/advisors` | `cnki-advisors` |
| `get_cnki_references` | `/papers/{paper_id}/references` | `cnki-references` |
| `get_cnki_resources` | `/papers/{paper_id}/resources` | `cnki-resources` |
| `read_cnki_content` | `/papers/{paper_id}/content` | `cnki-read` |

Search accepts `field=all|title|author|advisor|institution|major|keywords|abstract|clc`,
`degree=doctoral|master`, `institution`, exact `advisor`, `major`, `clc`,
`has_fulltext=1|0`, `year_from`, `year_to`, `terms=expand|exact`, `sort`, `limit`,
and the returned opaque `cursor`. The MCP search argument is `query`; HTTP uses `q`.
Unified search accepts `sources=ieee,arxiv,cnki`, maps `field=authors` to CNKI
`author`, and applies source filters only to their catalog. Omit sources for the
configured defaults. Unconfigured CNKI is ignored; unknown source names are errors.

References accept `offset`, `limit`, `version` and optional MCP/helper `order`.
Pin `version` while paging. Preserve explicit IEEE/arXiv/CNKI targets and the safe
Scholar fallback. Advisor aggregation uses `(institution, advisor)` identities,
not an external scholar profile. `query` filters advisor names (`q` over HTTP).

Reading accepts `format=markdown|text|html`, `limit=1000..48000`, `version` and
`cursor`. Follow `next_cursor` until null for full-paper work; every page is bound
to the same body hash, source identity, format and render version. Keep `version`
and section IDs in evidence citations. Inspect image counts and `warnings`.
`abstract_state=preview` is a truncated catalog abstract. A ready PDF with
`reading_ready=false` does not provide parsed text. Missing text returns 409;
do not call IEEE ensure or invent body content for it.

```sh
python scripts/cirdc_client.py search-unified '低噪声放大器' --sources ieee,arxiv,cnki
python scripts/cirdc_client.py cnki-search 'LNA' --degree doctoral --has-fulltext 1
python scripts/cirdc_client.py cnki-paper 1
python scripts/cirdc_client.py cnki-advisors --institution '示例大学'
python scripts/cirdc_client.py cnki-references 1 --limit 50
python scripts/cirdc_client.py cnki-resources 1
python scripts/cirdc_client.py cnki-read 1 --format markdown --limit 12000
```

Numeric IDs above are examples; resolve a real paper on the configured site first.
