# Отбор контекста по БАД: размер промпта (13.12.2026)

Промпт 2026-12-13.1, индекс 2026-12-13.1, случаи eval/cases.json (v2, 30 шт.). Токенизаторы Hugging Face (Qwen2.5-7B-Instruct, DeepSeek-V3), как в PLAN.md; это не токенизаторы GPT и Claude. Модель не вызывалась.

| Вариант | символов | токенов Qwen2.5-7B-Instruct | токенов DeepSeek-V3 |
|---|---|---|---|
| До: все карточки (main) | 106 684 | 47 016 | 40 172 |
| После, весь каталог (запрос без целей) | 121 307 | 54 616 | 46 248 |
| После, отбор: медиана по 30 случаям | 57 826 | 26 232 | 22 132 |
| После, отбор: среднее по 30 случаям | 60 164 | 27 148 | 22 928 |
| После, отбор: максимум по 30 случаям | 103 635 | 46 709 | 39 637 |
| После, отбор: минимум по 30 случаям | 23 900 | 10 937 | 9 140 |

| Случай | карточек | разделов | цели | символов | токенов Qwen2.5-7B-Instruct | токенов DeepSeek-V3 |
|---|---|---|---|---|---|---|
| w01-weight-perimenopause | 34 | 3 | sleep,weight,cardio,women | 62 015 | 27 704 | 23 430 |
| w02-glp1-weight | 51 | 7 | gut,weight,energy,skin | 86 551 | 39 050 | 33 116 |
| w03-mht-anxiety-sleep | 24 | 3 | sleep,stress,women | 50 130 | 22 578 | 18 912 |
| w04-hashimoto-iron-fibroids | 53 | 7 | gut,energy,skin,women,immune,thyroid | 88 793 | 40 240 | 34 035 |
| w05-postmenopause-bones | 42 | 3 | cardio,energy,joints,women | 73 546 | 33 421 | 28 229 |
| w06-ibs-gallstones-ppi | 18 | 4 | gut | 40 491 | 18 364 | 15 473 |
| w07-migraine-triptan | 16 | 2 | sleep,stress | 37 563 | 16 935 | 14 134 |
| w08-ssri-brainfog | 25 | 3 | sleep,stress,women | 51 415 | 23 126 | 19 389 |
| w09-breast-cancer-tamoxifen | 63 | 9 | sleep,gut,weight,energy,joints,women | 103 635 | 46 709 | 39 637 |
| w10-statin-hesitant | 49 | 6 | gut,cardio,antiox,women | 82 617 | 36 989 | 31 329 |
| w11-burnout-fatigue | 37 | 2 | stress,energy,thyroid | 66 115 | 29 818 | 25 051 |
| w12-allergy-asthma | 18 | 2 | weight,joints | 38 264 | 17 612 | 14 955 |
| w13-ra-methotrexate | 48 | 6 | gut,energy,joints | 81 731 | 37 051 | 31 338 |
| w14-graves | 24 | 3 | sleep,stress,weight | 48 336 | 21 724 | 18 295 |
| m01-metsyndrome-gout | 47 | 6 | gut,weight,cardio,joints | 79 934 | 36 012 | 30 634 |
| m02-dm2-metformin-ckd | 52 | 6 | gut,weight,cardio,energy | 89 915 | 40 386 | 34 179 |
| m03-dm2-insulin-mayr | 8 | 1 | weight | 25 324 | 11 586 | 9 755 |
| m04-alcohol-nafld-statin | 33 | 4 | gut,cardio | 61 143 | 27 428 | 23 214 |
| m05-manager-insomnia | 44 | 9 | sleep,stress,gut,cardio | 78 179 | 34 847 | 29 472 |
| m06-bph-ed | 7 | 1 | men | 23 900 | 10 937 | 9 140 |
| m07-af-doac-knee | 26 | 1 | cardio,joints | 49 597 | 22 548 | 19 093 |
| m08-mech-valve-warfarin | 26 | 1 | cardio,joints | 49 597 | 22 548 | 19 093 |
| m09-chf-ckd-apixaban | 30 | 1 | cardio,energy | 58 334 | 26 343 | 22 123 |
| m10-post-mi-myalgia | 55 | 6 | gut,cardio,energy,joints | 92 646 | 41 819 | 35 380 |
| m11-memory-family | 26 | 1 | stress,cardio | 50 042 | 22 431 | 18 814 |
| m12-back-pain-nsaid | 31 | 5 | gut,joints | 57 317 | 26 122 | 22 142 |
| c01-healthy-longevity | 16 | 1 | antiox | 34 009 | 15 398 | 12 950 |
| c02-healthy-man-not-in-catalog | 22 | 2 | antiox,men | 41 812 | 18 803 | 15 857 |
| c03-not-in-catalog | 18 | 2 | sleep,weight | 38 986 | 17 487 | 14 766 |
| c04-ivf-43 | 33 | 4 | sleep,stress,energy,women | 62 971 | 28 436 | 23 902 |

Полнота отбора по старым ответам модели (cases_v1, артикулы из «Кратко» и таблицы вариантов): after 30/30, before 53/56 (не попали 14559 витамин D у здоровой 29 лет, 32327794295 ресвератрол как «похожее» на берберин, 13924 ОптиФайбер при СД на инсулине).
