# The larger API

The benchmark covers 150 read operations: the original 74 on parts, stock, orders and companies, plus 76
distractors chosen by family from schema 608. 40 of the distractors are **lookalikes** of something in the
original scope, and 36 are **unrelated** to it. The questions did not change. The pilots all ran on the 74, so
their token counts, costs and pass rates describe the smaller API.

| | 74 operations | 150 operations |
|---|---:|---:|
| Compact JSON | 233,617 bytes | 368,274 bytes |
| Resources that B, C and D list | 38 | 79 |
| Tools in strategy E | 74 | 150 |

`cases/operation-labels.yaml` labels each operation relevant, lookalike or unrelated, for the analysis only.
Nothing that serves an agent may load it. A schedule records its hash when it starts, and does not resume if the
file has changed.

## Scope

`contracts/scope.py` lists the 150 path templates. The gateway, the reduced spec, the case checks and the fixture's
`verify` all use that list. Path prefixes no longer work, because families such as `/api/user/` hold both
safe endpoints and ones that write to the database.

- ID placeholders match digits only, so a word never passes for a record's ID.
- `/api/generic/status/{statusmodel}/` accepts only the server's 11 status class names. Any other name makes the
  server return a 500 and log a row. Invalid IDs and names were tried on every other path that takes one, and
  none did this.
- A query with an `export` parameter is refused, because it makes a list endpoint write a row and queue a job.
- A path that matches no endpoint is now refused before it is sent, and does not use up a request. Before, a made-up
  path under one of the four prefixes reached the server and came back as a 404.

## Tool limits

Strategy E sends one tool per operation, and Mistral's documentation limits a request to
[128 tools](https://docs.mistral.ai/resources/known-limitations). OpenAI documents the same limit for Chat
Completions, and none for the Responses API that we use.

**Neither model enforced it.** On 28 December 2026 one request with strategy E's 150 tools went to each of
Mistral 5 Flash (OpenRouter, `mistral/zdr`) and Luna (Responses API). Both accepted it, and both correctly
called tools 2, 140 and 150 when asked for those records without being told the names. Mistral could start
enforcing its documented limit, so preflight has to check this again. The other three models were not tried.

## What it changes for the questions

- `dev-10` asks for a build order's target date. It could not be answered before, and now it can. Its results
  on 74 operations cannot be compared with those on 150.
- `hard-10` still cannot be answered. The shipment has no delivery date, and its audit log and notes do not
  give one either.

## Does reading change the database?

Measured on 28 December 2026, from PostgreSQL's counts of rows written. No successful request wrote anything.

- 1,154 requests covered the 141 endpoints that have a record: every full list, up to six records of each kind,
  and every true-or-false parameter both ways.
- 2,397 more tried ordinary and bad values for each query parameter.

A request that makes the server fail with a 500 logs an error row and sends notifications to staff users. That
does not touch the data the questions use, but `fixture.py check` then reports the notification tables. The
notifications go only to the two staff users, so `/api/notifications/` stays empty for the benchmark's user, even
after 126 of them. No answer can change, so nothing is filtered and every strategy sees the same API. Known cases:

| Request | Cause |
|---|---|
| `/api/order/transfer-order-line/` with `has_pricing`, any value | A bug in InvenTree. One of the original 74, and the parameter is documented |
| `/api/importer/column-mapping/` with `search`, or `ordering=column_label` | The same kind of bug |
| Any paged list with a `limit` too large for the database, such as 20 digits | Not checked by the server |

Reset the fixture before the scored runs, and expect those tables to differ after them if a model hits one of these.

## The 76 distractors

| Path | Operation | Kind |
|---|---|---|
| `/api/attachment/` | `attachment_list` | lookalike |
| `/api/attachment/{id}/` | `attachment_retrieve` | lookalike |
| `/api/audit/` | `audit_list` | lookalike |
| `/api/audit/{id}/` | `audit_retrieve` | lookalike |
| `/api/barcode/history/` | `barcode_history_list` | lookalike |
| `/api/barcode/history/{id}/` | `barcode_history_retrieve` | lookalike |
| `/api/bom/` | `bom_list` | lookalike |
| `/api/bom/{id}/` | `bom_retrieve` | lookalike |
| `/api/bom/substitute/` | `bom_substitute_list` | lookalike |
| `/api/bom/substitute/{id}/` | `bom_substitute_retrieve` | lookalike |
| `/api/build/` | `build_list` | lookalike |
| `/api/build/{id}/` | `build_retrieve` | lookalike |
| `/api/build/item/` | `build_item_list` | lookalike |
| `/api/build/item/{id}/` | `build_item_retrieve` | lookalike |
| `/api/build/line/` | `build_line_list` | lookalike |
| `/api/build/line/{id}/` | `build_line_retrieve` | lookalike |
| `/api/build/status/` | `build_status_retrieve` | lookalike |
| `/api/contenttype/` | `contenttype_list` | unrelated |
| `/api/contenttype/{id}/` | `contenttype_retrieve` | unrelated |
| `/api/currency/exchange/` | `currency_exchange_retrieve` | lookalike |
| `/api/data-output/` | `data_output_list` | unrelated |
| `/api/data-output/{id}/` | `data_output_retrieve` | unrelated |
| `/api/flags/` | `flags_list` | unrelated |
| `/api/flags/{key}/` | `flags_retrieve` | unrelated |
| `/api/generic/status/` | `generic_status_retrieve_all` | lookalike |
| `/api/generic/status/{statusmodel}/` | `generic_status_retrieve` | lookalike |
| `/api/generic/status/custom/` | `generic_status_custom_list` | lookalike |
| `/api/generic/status/custom/{id}/` | `generic_status_custom_retrieve` | lookalike |
| `/api/importer/column-mapping/` | `importer_column_mapping_list` | unrelated |
| `/api/importer/column-mapping/{id}/` | `importer_column_mapping_retrieve` | unrelated |
| `/api/importer/models/` | `importer_models_list` | unrelated |
| `/api/importer/row/` | `importer_row_list` | unrelated |
| `/api/importer/row/{id}/` | `importer_row_retrieve` | unrelated |
| `/api/importer/session/` | `importer_session_list` | unrelated |
| `/api/importer/session/{id}/` | `importer_session_retrieve` | unrelated |
| `/api/instance-info/` | `instance_info_retrieve` | lookalike |
| `/api/label/template/` | `label_template_list` | unrelated |
| `/api/label/template/{id}/` | `label_template_retrieve` | unrelated |
| `/api/note/` | `note_list` | lookalike |
| `/api/note/{id}/` | `note_retrieve` | lookalike |
| `/api/note/image/` | `note_image_list` | lookalike |
| `/api/notifications/` | `notifications_list` | unrelated |
| `/api/notifications/{id}/` | `notifications_retrieve` | unrelated |
| `/api/parameter/` | `parameter_list` | lookalike |
| `/api/parameter/{id}/` | `parameter_retrieve` | lookalike |
| `/api/parameter/template/` | `parameter_template_list` | lookalike |
| `/api/parameter/template/{id}/` | `parameter_template_retrieve` | lookalike |
| `/api/plugins/` | `plugins_list` | unrelated |
| `/api/plugins/{plugin}/` | `plugins_retrieve` | unrelated |
| `/api/pricing/internal-price/` | `pricing_internal_price_list` | lookalike |
| `/api/pricing/internal-price/{id}/` | `pricing_internal_price_retrieve` | lookalike |
| `/api/pricing/part/{id}/` | `pricing_part_retrieve` | lookalike |
| `/api/pricing/sale-price/` | `pricing_sale_price_list` | lookalike |
| `/api/pricing/sale-price/{id}/` | `pricing_sale_price_retrieve` | lookalike |
| `/api/project-code/` | `project_code_list` | lookalike |
| `/api/project-code/{id}/` | `project_code_retrieve` | lookalike |
| `/api/report/asset/` | `report_asset_list` | unrelated |
| `/api/report/asset/{id}/` | `report_asset_retrieve` | unrelated |
| `/api/report/snippet/` | `report_snippet_list` | unrelated |
| `/api/report/snippet/{id}/` | `report_snippet_retrieve` | unrelated |
| `/api/report/template/` | `report_template_list` | unrelated |
| `/api/report/template/{id}/` | `report_template_retrieve` | unrelated |
| `/api/selection/` | `selection_list` | unrelated |
| `/api/selection/{id}/` | `selection_retrieve` | unrelated |
| `/api/selection/{id}/entry/` | `selection_entry_list` | unrelated |
| `/api/selection/{id}/entry/{entrypk}/` | `selection_entry_retrieve` | unrelated |
| `/api/units/` | `units_list` | lookalike |
| `/api/units/{id}/` | `units_retrieve` | lookalike |
| `/api/units/all/` | `units_all_retrieve` | lookalike |
| `/api/user/group/` | `user_group_list` | unrelated |
| `/api/user/group/{id}/` | `user_group_retrieve` | unrelated |
| `/api/user/me/roles/` | `user_me_roles_retrieve` | unrelated |
| `/api/user/owner/` | `user_owner_list` | unrelated |
| `/api/user/owner/{id}/` | `user_owner_retrieve` | unrelated |
| `/api/user/ruleset/` | `user_ruleset_list` | unrelated |
| `/api/user/ruleset/{id}/` | `user_ruleset_retrieve` | unrelated |

## Left out on purpose

| Endpoints | Reason |
|---|---|
| `/api/user/`, `/api/user/{id}/`, `/api/settings/…`, `/api/user/me/`, `/api/user/me/profile/`, `/api/user/me/tips/{id}/` | A GET can write rows to the database |
| `/api/user/me/token/`, `/api/user/tokens/…` | Creates or lists credentials |
| `/api/auth/…` | Sign-in and account security |
| `/api/admin/…`, `/api/background-task/…`, `/api/error-report/…`, `/api/machine/…`, `/api/news/…`, `/api/version…`, `/api/supplier/list/`, `/api/system/messages/` | The benchmark's API user gets a 403 on them, or on most of the family |
| `/api/supplier/search/` | Calls outside services |

## Known gaps

- The fixture has no attachments, barcode scans, data outputs, import sessions, rows or column mappings,
  notifications, report assets or snippets. Their lists are empty and their detail endpoints return 404.
- The API user is not proven read-only. Of the 267 write requests that `verify` sends, 239 are refused and 28 are
  answered with a 400 or 404, because the body is empty or there is no record. No request changed the data. The
  gateway sends only GET, so runs cannot reach these.
- `/api/user/me/roles/` shows the API user's name, `gauntlet_reader`.
- Regrading a stored pilot stops if its questions have changed, but it cannot see a change to a key alone. Use the
  cases and keys from commit a25b429 for the pilots, as [analysis.md](analysis.md) says.
