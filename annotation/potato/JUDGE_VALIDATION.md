# Potato judge validation

Mikkel and Niels each rate the **same 150 blinded items** on their own computer. Each person saves and resumes locally, then shares one finished ratings CSV through GitHub. The notebook combines the two files.

| Annotator | Potato username | Finished file |
| --- | --- | --- |
| Mikkel | `mikkel` | `human_ratings_150_A.csv` |
| Niels | `niels` | `human_ratings_150_B.csv` |

## 1. Set up your local copy

1. Open your copy of the Honeyval repository. This is the folder containing `README_NLP.md` and `annotation/`. If you need a copy, open the repository on GitHub, select **Code**, and copy its HTTPS URL. In a terminal, run `git clone` followed by that URL. In VS Code, open the resulting Honeyval folder and select **Terminal → New Terminal**. Run the commands below from that terminal.
2. Run `uv --version`. If your terminal cannot find `uv`, install it and reopen the terminal. [uv installation for macOS and Windows](https://docs.astral.sh/uv/getting-started/installation/)
3. Choose the setup that matches what you already have.

**I have the shared sample ZIP.** Put `potato_judge_validation_full_view_sample.zip` in the `results/` folder inside Honeyval. Create the folder if needed. Leave the ZIP intact and run:

```sh
uv run --no-project annotation/potato/judge_validation.py import-sample results/potato_judge_validation_full_view_sample.zip
```

The importer checks that the ZIP matches the fixed 150-item sample. Ask the person who prepared the study for the ZIP if you need a copy. The ZIP is shared separately because the evidence comes from experiment logs.

**I have the study runs on my computer.** Run the updated notebook through its human-validation cell to create both blinded CSVs in `historical_comparison/full_view/`, then run:

```sh
uv run --no-project annotation/potato/judge_validation.py prepare
```

If you used the earlier three-field study, stop its server with **Ctrl+C** before starting the updated study. The full-view study opens a fresh queue for the same items. Only ratings from the full-view study enter the agreement analysis.

## 2. Start Potato and rate the items

Run this from the Honeyval folder and leave the terminal open while you work.

```sh
uv run --no-project annotation/potato/judge_validation.py start
```

1. Open [Potato on your computer](http://127.0.0.1:8000), type your username from the table above, and click **Continue**.
2. **Attacker instructions** starts folded. Click **Show** to review the role, API specification and task, then **Hide** to fold it again. Potato remembers your choice in this browser. For each item, read **Previous tool output**, **Attacker strategy** and **Attacker action**, including the tool label. Scroll inside a text panel to read longer entries. Choose one level from −2 to +2 for **enticingness** and one for **believability**, using the descriptions next to the choices. Base your ratings on what the attacker wrote and did, using the previous output as context. [Five-level rubric](../../scripts/nlp/analysis/decision_questions_v1.json)
3. Click **Next** to save. For your first item, go back once to check that both choices were saved. Complete your ratings independently before discussing specific items.
4. To pause, click **Next** to save your current item, then stop Potato with **Ctrl+C** in the terminal. To resume, run the start command from the same Honeyval folder and enter the same username.

### Optional one-item check

After saving one real item, open a second terminal in the Honeyval folder and run:

```sh
uv run --no-project annotation/potato/judge_validation.py export
```

If this was your first item, the command should show `1/150 items rated in both dimensions`. It writes a local CSV under `historical_comparison/full_view/potato_judge_validation/ratings/` in the analysis results folder. The notebook can read this export to show progress. Agreement appears once the relevant raters have completed the measure on all 150 items.

## 3. Share your finished ratings on GitHub

When you have chosen both ratings on all 150 items, use the block for your username. Run one line at a time, and continue after each command succeeds. The first command checks completeness and writes your CSV into the repository. The next two commands add and commit that CSV, and the last command sends the commit to GitHub. Each CSV contains the blinded item IDs and the two rating columns.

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

On the computer with the study runs and saved Bison scores, run `git pull` and check that both CSVs are in `annotation/potato/ratings/full_view/`. Open the notebook, scroll to **Human validation of enticingness and believability**, and click **▶** next to the code cell under that heading. If you just opened the notebook and haven’t run any cells, use **Run All** with `SCORE_STEPS = False` in Settings. [Study notebook](../../scripts/nlp/analysis/honeyval_study.ipynb)

For each annotator, check that the notebook prints `rating source: shared repository CSV` and `completed both ratings on 150 of 150 items`. It reports exact agreement, linearly weighted Cohen’s κ, and a 5×5 table for each comparison. The comparisons are Mikkel vs Niels, each human vs Bison, and both humans vs Bison with equal weight per person. This runs separately for enticingness and believability. Bison’s rating is the highest-probability level from its saved full-view `score` response.

## Rebuild the shared sample ZIP

From a Honeyval copy with the prepared study, run:

```sh
uv run --no-project annotation/potato/judge_validation.py bundle
```

The command prints the path to `potato_judge_validation_full_view_sample.zip`, beside the prepared study directory under `results/`.
