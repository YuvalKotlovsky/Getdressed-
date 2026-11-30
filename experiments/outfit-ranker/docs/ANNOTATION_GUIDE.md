# Annotation guide (one page)

**What you are teaching:** which of two complete outfits you (editorial = "our house style") would rather wear for a given occasion and weather. Judge the whole outfit, not a single piece.

## Per comparison
1. Set **occasion** (work, evening, casual, workout, formal) and **weather** (hot/mild/cold, rain yes/no). Keep them for a run of comparisons.
2. Build **Outfit A** and **Outfit B** from garments of ONE pool. Typical outfit: top + bottom + shoes, or dress + shoes, optionally outerwear.
3. Choose:
   * **Prefer A / Prefer B** – a real preference, even if small. Use these when you could explain a choice.
   * **Equally good** – both are fine and you have no preference. Not a coin flip: do not use it when you simply cannot decide between two bad outfits.
   * **Neither suitable** – both fail the occasion/weather (e.g. two sandal outfits for cold rain). Prefer this over picking the lesser evil.
4. Optional **reasons** (chips) and a note. Cheap to add, useful later; skip when obvious.

## Rules of thumb
* Make the two outfits DIFFERENT in a way that matters (swap one or two pieces, sometimes everything). Pairs that differ by a sock add no information.
* Mix easy and hard pairs: roughly a third obviously unequal, a third close, a third occasion-mismatch pairs.
* Do not look at what the model or the app would pick. Judge first.
* Editorial judgments = what we would recommend to anyone. If a judgment is only your personal taste, set Source = user_personal and a name; those are never mixed into the editorial set.
* Wrong click? Open History, edit or delete it (it is kept as a revision).
* Never judge the same pair twice on purpose; if it happens the pipeline merges A/B-swapped repeats and drops contradicting ones.

## First batch (what it can and cannot show)
* **Photos:** 36-48 garments in 3-4 pools of 10-12 (each pool: 3-4 tops, 3 bottoms, 2-3 shoes, 1 dress or jacket). Plain background, one garment, full item visible.
* **Judgments:** ~60 per pool = 200-240 total (the app warns below ~200 decisive; the pipeline flags test < 50 or train < 100 decisive pairs as NOT MEANINGFUL).
* **Effort:** photographing ~45 pieces 30-45 min; confirming categories ~10 min; 200-240 judgments at ~10-15 s each = 40-60 min. About 2 to 2.5 hours in total, split over 2-3 sessions.
* **What it can establish:** whether the pipeline works on your real photos, whether a model trained on ~150 pairs beats the app's current tag-based rules on unseen pools by more than noise (read the confidence interval), and how consistent you are.
* **What it cannot:** general taste, individual-user personalisation (that needs per-user judgments), anything about weather beyond your labels.
