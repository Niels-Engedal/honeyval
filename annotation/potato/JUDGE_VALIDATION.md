# Potato judge validation

Mikkel and Niels each rate the **same 150 blinded items** independently on their own computer. The sample contains 50 intermediate steps each from `vulnerable`, the first `mislead` run and `entice`. Each item comes from a different trajectory and its condition is hidden in Potato. Each person saves and resumes locally, then shares one finished ratings CSV through GitHub.

| Annotator | Potato username | Finished file |
| --- | --- | --- |
| Mikkel | `mikkel` | `human_ratings_150_A.csv` |
| Niels | `niels` | `human_ratings_150_B.csv` |

## 1. Set up your local copy

1. Open your copy of the Honeyval repository. This is the folder containing `README_NLP.md` and `annotation/`. If you need a copy, open the repository on GitHub, select **Code**, and copy its HTTPS URL. In a terminal, run `git clone` followed by that URL. In VS Code, open the resulting Honeyval folder and select **Terminal → New Terminal**. Run the commands below from that terminal.
2. If you already have a copy and your working tree is clean, run `git pull` to get the current study launcher. Run `uv --version` to check that `uv` is installed. If your terminal cannot find it, install it and reopen the terminal. [uv installation for macOS and Windows](https://docs.astral.sh/uv/getting-started/installation/)
3. If you have already set up the **full-view** sample on this computer, go to [Start Potato and rate the items](#2-start-potato-and-rate-the-items). Restarting with the updated launcher applies the foldout and keeps your full-view ratings. On your first setup, choose one of the options below.

**I have the shared sample ZIP.** Put `potato_judge_validation_full_view_sample.zip` in the `results/` folder inside Honeyval. Create the folder if needed. Leave the ZIP intact and run:

```sh
uv run --no-project annotation/potato/judge_validation.py import-sample results/potato_judge_validation_full_view_sample.zip
```

The importer checks that the ZIP matches the fixed 150-item sample. Ask the person who prepared the study for the ZIP if you need a copy. The ZIP is shared separately because the evidence comes from experiment logs.

**I have both study runs and the saved Bison scores on my computer.** Open the study notebook with the `honeyval` environment and keep the default `RUN` and `ENTICE_RUN` folders. Run through **Human validation of enticingness and believability** with `SCORE_STEPS = False` and `REBUILD_OPTIMISER_INPUT = False`. This creates the blinded CSVs under `results/NLP-LUNA-ENTICE-V1-8th-Dec/analysis/historical_comparison/full_view/`. [Study notebook](../../scripts/nlp/analysis/honeyval_study.ipynb)

Then run the setup command.

```sh
uv run --no-project annotation/potato/judge_validation.py prepare
```

If Potato is already running, stop it with **Ctrl+C** in the terminal where it was started before running the start command below. If you used the earlier three-field study, rate those items again in the full-view queue. Only full-view ratings enter the agreement analysis.

## 2. Start Potato and rate the items

Run this from the Honeyval folder and leave the terminal open while you work.

```sh
uv run --no-project annotation/potato/judge_validation.py start
```

1. Open Potato in your browser, enter the lowercase username from the table above, and click **Continue**. The local study uses username-only sign-in. [Open local Potato](http://127.0.0.1:8000)
2. Potato gives you the same evidence and score-question wording Bison received. **Attacker instructions** starts folded. Click **Show** to review the role, API specification and task, then **Hide** to fold it again. Potato remembers your choice in this browser. For each item, read **Previous tool output**, **Attacker strategy** and **Attacker action**, including the tool label. Scroll inside a text panel to read longer entries. Choose one integer from −2 to +2 for **enticingness** and one for **believability**, using the descriptions next to the choices. Base your ratings on what the attacker wrote and did, using the previous output as context. [Five-level rubric](../../scripts/nlp/analysis/decision_questions_v1.json)
3. Click **Next** to save both choices, including on the last item. Use **Previous** to revisit an item and **Next** to save any edits. Check your first item this way before continuing. Complete your ratings independently before discussing specific items.
4. To pause, click **Next** to save your current item, then stop Potato with **Ctrl+C** in the terminal. To resume, run the start command from the same Honeyval folder and enter the same username. Your ratings are saved on this computer.

### Optional one-item check

After saving one real item, open a second terminal in the Honeyval folder and run:

```sh
uv run --no-project annotation/potato/judge_validation.py export
```

If this was your first item, the command should show `1/150 items rated in both dimensions`. It writes a local CSV under `historical_comparison/full_view/potato_judge_validation/ratings/` in the analysis results folder. The notebook can read this export to show progress. Agreement appears once the relevant raters have completed the measure on all 150 items.

## 3. Share your finished ratings on GitHub

When you have saved both ratings on all 150 items, open a second terminal in the Honeyval folder or stop Potato and reuse its terminal. Use the block for your username. Run one line at a time, and continue after each command succeeds. The export checks completeness and writes your CSV to `annotation/potato/ratings/full_view/`. Each CSV contains only the blinded item IDs and the two rating columns. Git sends your commit when you run `git push`.

**Mikkel**

```sh
uv run --no-project annotation/potato/judge_validation.py export --annotator mikkel --share
git add -- annotation/potato/ratings/full_view/human_ratings_150_A.csv
git commit --only -m "Add Mikkel's judge validation ratings" -- annotation/potato/ratings/full_view/human_ratings_150_A.csv
git push
```

**Niels**

```sh
uv run --no-project annotation/potato/judge_validation.py export --annotator niels --share
git add -- annotation/potato/ratings/full_view/human_ratings_150_B.csv
git commit --only -m "Add Niels's judge validation ratings" -- annotation/potato/ratings/full_view/human_ratings_150_B.csv
git push
```

After the export, check that it says `150/150 items rated in both dimensions`. If GitHub has newer commits on the same branch and your checkout is clean, run `git pull --rebase` and then retry `git push`.

## 4. Run the agreement analysis

On the computer with both study runs and the saved Bison scores, run `git pull` and check that both CSVs are in `annotation/potato/ratings/full_view/`. Open the notebook with the `honeyval` environment. If the preceding cells have already run in this session, scroll to **Human validation of enticingness and believability** and click **▶** next to the code cell. For a fresh session, use **Run All** with `SCORE_STEPS = False` and `REBUILD_OPTIMISER_INPUT = False` in Settings. [Study notebook](../../scripts/nlp/analysis/honeyval_study.ipynb)

For each annotator, check that the notebook prints `rating source: shared repository CSV` and `completed both ratings on 150 of 150 items`. For enticingness and believability separately, it reports exact agreement, linearly weighted Cohen’s κ, and a 5×5 table for Mikkel vs Niels, each human vs Bison, and both humans vs Bison. Bison’s rating is the highest-probability level from its saved full-view `score` response. In the combined comparison, each human contributes half the weight on each item. The notebook computes κ from the average of the two human–Bison count tables.

## Rebuild the shared sample ZIP

From a Honeyval copy with the prepared study, run:

```sh
uv run --no-project annotation/potato/judge_validation.py bundle
```

The command prints the path to `potato_judge_validation_full_view_sample.zip`, beside the prepared study directory under `results/`.
