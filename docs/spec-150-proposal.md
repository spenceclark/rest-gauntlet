# Proposal: a larger API

Not built yet. Strategy E sends one tool per operation, and Mistral's documentation limits a request to
[128 tools](https://docs.mistral.ai/resources/known-limitations). OpenAI documents the same limit for Chat
Completions, and none for the Responses API that we use.

**Neither model enforced it.** On 28 December 2026 one request with strategy E's 150 tools went to each of
Mistral 5 Flash (OpenRouter, `mistral/zdr`) and Luna (Responses API). Both accepted it, and both correctly
called tools 2, 140 and 150 when asked for those records without being told the names. Mistral could start
enforcing its documented limit, so preflight has to check this again. The other three models were not tried.

These are the 76 read operations proposed on top of the original 74, chosen by family from schema 608.
Leaving out 22 of them gives 128 in total. "Close" means that it resembles something in the original scope.

| Path | Operation | Kind | Also in 128 |
|---|---|---|---|
| `/api/attachment/` | `attachment_list` | close |  |
| `/api/attachment/{id}/` | `attachment_retrieve` | close |  |
| `/api/audit/` | `audit_list` | close | yes |
| `/api/audit/{id}/` | `audit_retrieve` | close | yes |
| `/api/barcode/history/` | `barcode_history_list` | close |  |
| `/api/barcode/history/{id}/` | `barcode_history_retrieve` | close |  |
| `/api/bom/` | `bom_list` | close | yes |
| `/api/bom/{id}/` | `bom_retrieve` | close | yes |
| `/api/bom/substitute/` | `bom_substitute_list` | close | yes |
| `/api/bom/substitute/{id}/` | `bom_substitute_retrieve` | close | yes |
| `/api/build/` | `build_list` | close | yes |
| `/api/build/{id}/` | `build_retrieve` | close | yes |
| `/api/build/item/` | `build_item_list` | close | yes |
| `/api/build/item/{id}/` | `build_item_retrieve` | close | yes |
| `/api/build/line/` | `build_line_list` | close | yes |
| `/api/build/line/{id}/` | `build_line_retrieve` | close | yes |
| `/api/build/status/` | `build_status_retrieve` | close | yes |
| `/api/currency/exchange/` | `currency_exchange_retrieve` | close | yes |
| `/api/data-output/` | `data_output_list` | unrelated |  |
| `/api/data-output/{id}/` | `data_output_retrieve` | unrelated |  |
| `/api/flags/` | `flags_list` | unrelated |  |
| `/api/flags/{key}/` | `flags_retrieve` | unrelated |  |
| `/api/generic/status/` | `generic_status_retrieve_all` | close | yes |
| `/api/generic/status/{statusmodel}/` | `generic_status_retrieve` | close | yes |
| `/api/generic/status/custom/` | `generic_status_custom_list` | close | yes |
| `/api/generic/status/custom/{id}/` | `generic_status_custom_retrieve` | close | yes |
| `/api/importer/column-mapping/` | `importer_column_mapping_list` | unrelated |  |
| `/api/importer/column-mapping/{id}/` | `importer_column_mapping_retrieve` | unrelated |  |
| `/api/importer/models/` | `importer_models_list` | unrelated |  |
| `/api/importer/row/` | `importer_row_list` | unrelated |  |
| `/api/importer/row/{id}/` | `importer_row_retrieve` | unrelated |  |
| `/api/importer/session/` | `importer_session_list` | unrelated |  |
| `/api/importer/session/{id}/` | `importer_session_retrieve` | unrelated |  |
| `/api/instance-info/` | `instance_info_retrieve` | close | yes |
| `/api/label/template/` | `label_template_list` | unrelated | yes |
| `/api/label/template/{id}/` | `label_template_retrieve` | unrelated | yes |
| `/api/note/` | `note_list` | close | yes |
| `/api/note/{id}/` | `note_retrieve` | close | yes |
| `/api/note/image/` | `note_image_list` | close |  |
| `/api/notifications/` | `notifications_list` | unrelated | yes |
| `/api/notifications/{id}/` | `notifications_retrieve` | unrelated | yes |
| `/api/parameter/` | `parameter_list` | close | yes |
| `/api/parameter/{id}/` | `parameter_retrieve` | close | yes |
| `/api/parameter/template/` | `parameter_template_list` | close | yes |
| `/api/parameter/template/{id}/` | `parameter_template_retrieve` | close | yes |
| `/api/plugins/` | `plugins_list` | unrelated | yes |
| `/api/plugins/{plugin}/` | `plugins_retrieve` | unrelated | yes |
| `/api/pricing/internal-price/` | `pricing_internal_price_list` | close | yes |
| `/api/pricing/internal-price/{id}/` | `pricing_internal_price_retrieve` | close | yes |
| `/api/pricing/part/{id}/` | `pricing_part_retrieve` | close | yes |
| `/api/pricing/sale-price/` | `pricing_sale_price_list` | close | yes |
| `/api/pricing/sale-price/{id}/` | `pricing_sale_price_retrieve` | close | yes |
| `/api/project-code/` | `project_code_list` | close | yes |
| `/api/project-code/{id}/` | `project_code_retrieve` | close | yes |
| `/api/report/asset/` | `report_asset_list` | unrelated | yes |
| `/api/report/asset/{id}/` | `report_asset_retrieve` | unrelated | yes |
| `/api/report/snippet/` | `report_snippet_list` | unrelated | yes |
| `/api/report/snippet/{id}/` | `report_snippet_retrieve` | unrelated | yes |
| `/api/report/template/` | `report_template_list` | unrelated | yes |
| `/api/report/template/{id}/` | `report_template_retrieve` | unrelated | yes |
| `/api/selection/` | `selection_list` | unrelated |  |
| `/api/selection/{id}/` | `selection_retrieve` | unrelated |  |
| `/api/selection/{id}/entry/` | `selection_entry_list` | unrelated |  |
| `/api/selection/{id}/entry/{entrypk}/` | `selection_entry_retrieve` | unrelated |  |
| `/api/units/` | `units_list` | close | yes |
| `/api/units/{id}/` | `units_retrieve` | close | yes |
| `/api/units/all/` | `units_all_retrieve` | close | yes |
| `/api/user/` | `user_list` | unrelated | yes |
| `/api/user/{id}/` | `user_retrieve` | unrelated | yes |
| `/api/user/group/` | `user_group_list` | unrelated | yes |
| `/api/user/group/{id}/` | `user_group_retrieve` | unrelated | yes |
| `/api/user/me/roles/` | `user_me_roles_retrieve` | unrelated | yes |
| `/api/user/owner/` | `user_owner_list` | unrelated | yes |
| `/api/user/owner/{id}/` | `user_owner_retrieve` | unrelated | yes |
| `/api/user/ruleset/` | `user_ruleset_list` | unrelated |  |
| `/api/user/ruleset/{id}/` | `user_ruleset_retrieve` | unrelated |  |

## Left out on purpose

| Endpoints | Reason |
|---|---|
| `/api/settings/…`, `/api/user/me/`, `/api/user/me/profile/`, `/api/user/me/tips/{id}/` | A GET can write rows to the database |
| `/api/user/me/token/`, `/api/user/tokens/…` | Creates or lists credentials |
| `/api/auth/…` | Sign-in and account security |
| `/api/admin/…`, `/api/background-task/…`, `/api/error-report/…`, `/api/machine/…`, `/api/news/…`, `/api/version…`, `/api/supplier/list/`, `/api/system/messages/` | The benchmark's API user gets a 403 on them, or on most of the family |
| `/api/supplier/search/` | Calls outside services |

A scope made of path prefixes no longer works, because `/api/user/` holds both kinds. The allowlist has to
match the path templates in the operation manifest.
