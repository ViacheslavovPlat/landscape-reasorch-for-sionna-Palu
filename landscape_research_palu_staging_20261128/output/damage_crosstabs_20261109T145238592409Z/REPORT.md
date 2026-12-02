# Кросс-таблицы исходных значений

None — исходная строка; смысл не установлен. Классы не назначались.

## damage_gra × dmg_src_id

| damage_gra | 0 | 1 | 2 | 3 | 997 |
|---|---:|---:|---:|---:|---:|
| Damaged | 0 | 11 | 4790 | 319 | 3 |
| Destroyed | 0 | 11 | 3437 | 1893 | 11 |
| None | 10 | 0 | 0 | 265 | 105267 |
| Possibly damaged | 0 | 35 | 5525 | 832 | 88 |

## damage_gra × or_src_id

| damage_gra | 1 | 2 | 3 | 6 | 994 | 997 |
|---|---:|---:|---:|---:|---:|---:|
| Damaged | 335 | 10 | 47 | 0 | 4469 | 262 |
| Destroyed | 766 | 30 | 4 | 0 | 2829 | 1723 |
| None | 10 | 0 | 0 | 0 | 89138 | 16394 |
| Possibly damaged | 627 | 26 | 33 | 56 | 4870 | 868 |

## damage_gra × notation

| damage_gra | Building point | None |
|---|---:|---:|
| Damaged | 986 | 4137 |
| Destroyed | 3364 | 1988 |
| None | 67816 | 37726 |
| Possibly damaged | 3167 | 3313 |

## damage_gra × det_method

| damage_gra | None | Not Applicable | Photo-interpretation |
|---|---:|---:|---:|
| Damaged | 4397 | 226 | 500 |
| Destroyed | 3813 | 279 | 1260 |
| None | 105517 | 25 | 0 |
| Possibly damaged | 4727 | 864 | 889 |

## damage_gra × dataset

| damage_gra | EMSR317_01LOMBONGA_GRA_v1_built_up_p | EMSR317_02LENDE_GRA_v1_built_up_p | EMSR317_03TOMPE_GRA_v1_built_up_p | EMSR317_04DAMPAL_GRA_v1_built_up_p | EMSR317_05OTI_GRA_v1_built_up_p | EMSR317_06PALUWEST_GRA_v1_built_up_p | EMSR317_07PALU_GRA_v1_built_up_p | EMSR317_08PALUEAST_GRA_v1_built_up_p | EMSR317_09DONGGALA_GRA_v1_built_up_p | EMSR317_10PELABUHAN_GRA_v1_built_up_p | EMSR317_11PALUEAST_GRA_v1_built_up_p | EMSR317_12PALUSOUTH_GRA_v1_built_up_p | EMSR317_13PALUSOUTHEAST_GRA_v1_built_up_p | EMSR317_14DOLO_GRA_v1_built_up_p | EMSR317_15DOLOEAST_GRA_v1_built_up_p | EMSR317_16SOULOWPATUA_GRA_v1_built_up_p | EMSR317_17SIBAWI_GRA_v1_built_up_p | EMSR317_18PAKOELI_GRA_v1_built_up_p |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Damaged | 11 | 71 | 121 | 6 | 3 | 243 | 4145 | 127 | 10 | 10 | 7 | 21 | 122 | 75 | 151 | 0 | 0 | 0 |
| Destroyed | 11 | 21 | 73 | 0 | 2 | 374 | 1991 | 692 | 30 | 1 | 24 | 26 | 1509 | 3 | 450 | 0 | 144 | 1 |
| None | 0 | 0 | 0 | 0 | 1418 | 533 | 37726 | 0 | 0 | 0 | 16482 | 33033 | 16350 | 0 | 0 | 0 | 0 | 0 |
| Possibly damaged | 35 | 117 | 130 | 3 | 2 | 1485 | 3313 | 174 | 26 | 56 | 3 | 10 | 592 | 146 | 325 | 56 | 5 | 2 |

## Дополнительный счётчик

None с dmg_src_id != 997: **275**.

Все пять таблиц независимо суммируются в 122497 записей. Пропуски проверены; строка None не преобразована в NULL.