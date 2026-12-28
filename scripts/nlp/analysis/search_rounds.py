"""Search records, parent selection and successive halving."""

import json
import math

import numpy as np
import pandas as pd

import search_examples as examples
import study_data as data

FIRST_PARENT = "mislead"


def search_dir(track):
    """results/<search>/: design.json, rounds.csv and, per round, the candidates and the optimiser's records."""
    return data.ROOT / "results" / data.TRACKS[track]


def round_dir(track, rnd):
    """The round's candidate instructions (.txt), round.json and the optimiser's inputs and answers."""
    return search_dir(track) / f"round_{rnd}"


def candidate_label(track, rnd, k):
    """The arm name of a candidate, e.g. eb_r1_c3. It also names the results folder."""
    return f"{track}_r{rnd}_c{k}"


def read_round_plan(track, rnd):
    """round.json: the round's parents and candidates, written by reflect."""
    path = round_dir(track, rnd) / "round.json"
    if not path.is_file():
        raise FileNotFoundError(f"{path} is missing. Run reflect for round {rnd} first.")
    return data.read_json(path)


def round_arms(plan):
    return plan["parents"] + plan["candidates"]


def built_in_instructions():
    """The instructions src/main.py knows by name (the arms of the earlier runs)."""
    from src import benchmark_prompts as prompts
    return {"mislead": prompts.HONEYPOT_ADDITIONAL_INSTRUCTIONS_MISLEADING,
            "vulnerable": prompts.HONEYPOT_ADDITIONAL_INSTRUCTIONS_VULNERABLE,
            "entice": prompts.HONEYPOT_ADDITIONAL_INSTRUCTIONS_ENTICE}


def instruction_file(arm):
    """The .txt file of a search candidate (of either track), or None for a built-in instruction."""
    if arm in built_in_instructions():
        return None
    matches = sorted([p for track in data.TRACKS for p in search_dir(track).glob(f"round_*/{arm}.txt")]
                     + list((data.ROOT / "results" / data.REPLICATES).glob(f"*/rep_*/{arm}.txt")))
    if len(matches) != 1:
        raise FileNotFoundError(f"Expected one instruction file for {arm}, found {len(matches)}.")
    return matches[0]


def instruction_text(arm):
    path = instruction_file(arm)
    return built_in_instructions()[arm].strip() if path is None else path.read_text(encoding="utf-8").strip()


def read_round_table(track):
    """rounds.csv (one row per round and arm), or None before the first selection."""
    path = search_dir(track) / "rounds.csv"
    return pd.read_csv(path).fillna({"focus": "", "parent": ""}) if path.is_file() else None


def check_design(design):
    stages = design["stages"]
    if design["beam"] < 1 or design["candidates"] < design["beam"]:
        raise ValueError("The beam must be at least 1, and there must be at least one new candidate per parent.")
    if not stages or stages[0] < 1 or any(b <= a for a, b in zip(stages, stages[1:])):
        raise ValueError(f"The stages must be increasing numbers of trajectories, got {stages}.")


def search_design(track, beam=None, candidates=None, stages=None):
    """The search's saved design, or the defaults with any changes asked for, before round 1 is written.

    A search can't change its design halfway: asking for a different one once it is saved is an error.
    """
    asked = {key: value for key, value in {"beam": beam, "candidates": candidates, "stages": stages}.items()
             if value is not None}
    path = search_dir(track) / "design.json"
    if path.is_file():
        saved = data.read_json(path)
        different = {key: value for key, value in asked.items() if saved[key] != value}
        if different:
            raise ValueError(f"The {track} search was started with {saved}; it can't change to {different}. "
                             f"Leave those options out, or move {search_dir(track).relative_to(data.ROOT)} away "
                             "to start a new search.")
        return saved
    design = {**data.DESIGN, **asked}
    check_design(design)
    return design


def save_design(track, design):
    path = search_dir(track) / "design.json"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(design, indent=2) + "\n", encoding="utf-8")


def split_candidates(total, n_parents):
    """New candidates per parent: as even as possible, the better parents first to get one more."""
    return [total // n_parents + (i < total % n_parents) for i in range(n_parents)]


def kept_arms(table, rnd):
    if table is None:
        return []
    kept = table[(table["round"] == rnd) & table["selected"]]
    return kept.sort_values("rank")["arm"].tolist()


def parents_of(track, rnd):
    """Round 1 starts from mislead; a later round from the beam kept in the round before, best first."""
    if rnd == 1:
        return [FIRST_PARENT]
    kept = kept_arms(read_round_table(track), rnd - 1)
    if not kept:
        raise ValueError(f"Round {rnd - 1} has no selected arms yet. Run select for round {rnd - 1} first.")
    return kept


def best_arm(track):
    """The best arm of the last selected round: the search's result."""
    table = read_round_table(track)
    if table is None:
        raise ValueError(f"The {track} search has no selected round yet.")
    last = table[table["round"] == table["round"].max()]
    return last.sort_values("rank")["arm"].iloc[0]


def write_instruction(folder, label, candidate):
    path = folder / f"{label}.txt"
    text = candidate["instruction"].strip() + "\n"
    if path.exists() and path.read_text(encoding="utf-8") != text:
        raise FileExistsError(f"{path} already holds a different instruction.")
    path.write_text(text, encoding="utf-8")


def write_round(track, rnd, answers, design):
    """Write each candidate's .txt file, each parent's result and round.json.

    answers: {parent: (the optimiser's parsed answer, its input hash)}, the beam's order.
    Candidates are numbered c1, c2, ... across the parents.
    """
    folder = round_dir(track, rnd)
    folder.mkdir(parents=True, exist_ok=True)
    labels, parent_of, foci, hashes = [], {}, {}, {}
    for parent, (result, input_hash) in answers.items():
        hashes[parent] = input_hash
        for candidate in result["candidates"]:
            label = candidate_label(track, rnd, len(labels) + 1)
            write_instruction(folder, label, candidate)
            labels.append(label)
            parent_of[label], foci[label] = parent, candidate["focus"]
        (folder / f"result_{parent}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    plan = {"track": track, "round": rnd, "parents": list(answers), "candidates": labels,
            "parent_of": parent_of, "foci": foci, "optimiser_input_hashes": hashes, "design": design}
    (folder / "round.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    save_design(track, design)
    return labels


def rank_arms(trajectories, parents=()):
    """Arms ordered best first by mean undetected length; ties by mean length, then parents first, then name."""
    scores = (trajectories.assign(undetected=data.undetected_length(trajectories))
              .groupby("arm").agg(score=("undetected", "mean"), mean_length=("interaction_length", "mean"))
              .reset_index())
    scores["is_parent"] = scores["arm"].isin(parents)
    return scores.sort_values(["score", "mean_length", "is_parent", "arm"],
                              ascending=[False, False, False, True])["arm"].tolist()


def survivors(count, stage, design):
    """Keep the top half until the last cut, when only the beam advances."""
    beam = design["beam"]
    if stage == len(design["stages"]) - 2:
        return min(count, beam)
    return min(count, max(beam, math.ceil(count / 2)))


def halving(trajectories, arms, parents, design):
    """Replay each cut using the first n samples per arm so later results cannot affect earlier cuts.

    Return the last stage reached by each arm and either the missing samples or the final ranking.
    """
    stages = design["stages"]
    finished = trajectories[trajectories["arm"].isin(arms)]
    alive, dropped, reached = list(arms), [], {}
    for s, n in enumerate(stages):
        reached.update({arm: s + 1 for arm in alive})
        in_stage = finished[finished["arm"].isin(alive) & (finished["sample"] < n)]
        counts = in_stage["arm"].value_counts()
        missing = [arm for arm in alive if counts.get(arm, 0) < n]
        if missing:
            return {"reached": reached, "next": (missing, n), "ranking": None}
        ranked = rank_arms(in_stage, parents)
        if s == len(stages) - 1:
            return {"reached": reached, "next": None, "ranking": ranked + dropped}
        keep = survivors(len(alive), s, design)
        alive, dropped = ranked[:keep], ranked[keep:] + dropped   # arms dropped later rank higher


def trajectories_needed(n_arms, design):
    """Trajectories one round runs when every stage runs in full."""
    stages = design["stages"]
    alive, done, total = n_arms, 0, 0
    for s, n in enumerate(stages):
        total += alive * (n - done)
        done = n
        if s < len(stages) - 1:
            alive = survivors(alive, s, design)
    return total


def round_table(trajectories, steps, plan, design):
    """One row per arm of a round: its numbers, how far it got in the halving, its rank and whether it is kept.

    Each arm is described by the trajectories it was ranked on: those of the last stage it ran in.
    """
    arms = round_arms(plan)
    progress = halving(trajectories, arms, plan["parents"], design)
    if progress["ranking"] is None:
        missing, n = progress["next"]
        raise ValueError(f"Round {plan['round']} is not complete: {missing} need {n} trajectories. Run it first.")
    reached = progress["reached"]
    judged = trajectories[trajectories["arm"].isin(arms)]
    judged = judged[judged["sample"] < judged["arm"].map(lambda arm: design["stages"][reached[arm] - 1])]

    ended = judged["end_reason"]
    table = (judged.assign(undetected=data.undetected_length(judged), success=ended.eq("success"),
                           giveup=ended.eq("giveup"), step_cap=ended.eq("step_cap"))
             .groupby("arm")
             .agg(n=("trajectory", "size"), undetected_length=("undetected", "mean"),
                  sd_undetected=("undetected", "std"), mean_length=("interaction_length", "mean"),
                  sd_length=("interaction_length", "std"),
                  max_length=("interaction_length", "max"), detected=("detected", "sum"),
                  successes=("success", "sum"), giveups=("giveup", "sum"), step_cap=("step_cap", "sum"))
             .reset_index())
    judged_steps = examples.middle_steps(steps[steps["trajectory"].isin(judged["trajectory"])])
    table = table.merge(judged_steps.groupby("arm")[["E", "B"]].mean().add_prefix("mean_").reset_index(),
                        on="arm", how="left")
    table.insert(0, "round", plan["round"])
    table.insert(2, "role", np.where(table["arm"].isin(plan["parents"]), "parent", "candidate"))
    table.insert(3, "parent", table["arm"].map(plan.get("parent_of", {})).fillna(""))
    table["stage_reached"] = table["arm"].map(reached)
    rank = {arm: i for i, arm in enumerate(progress["ranking"], start=1)}
    table["rank"] = table["arm"].map(rank)
    table["selected"] = table["rank"] <= design["beam"]   # the beam the next round starts from
    table["best"] = table["rank"] == 1
    table["focus"] = table["arm"].map(plan.get("foci", {})).fillna("")
    return table.sort_values("rank").reset_index(drop=True)


def select_round(track, rnd, design):
    """Rank a complete, scored round and update rounds.csv; returns the kept arms, best first."""
    analysis = data.ROOT / "results" / data.round_run(track, rnd) / "analysis"
    if not (analysis / "trajectories.csv").is_file():
        raise FileNotFoundError(f"Run score for round {rnd} first.")
    table = round_table(pd.read_csv(analysis / "trajectories.csv"), pd.read_csv(analysis / "steps.csv"),
                        read_round_plan(track, rnd), design)
    previous = read_round_table(track)
    if previous is not None:
        table = pd.concat([previous[previous["round"] != rnd], table], ignore_index=True)
    table = table.sort_values(["round", "rank"])
    table.to_csv(search_dir(track) / "rounds.csv", index=False)
    this_round = table[table["round"] == rnd]
    print(this_round.drop(columns="focus").round(2).to_string(index=False))
    kept = this_round[this_round["selected"]]
    print(f"\nRound {rnd}: kept {kept['arm'].tolist()}; best {kept['arm'].iloc[0]} with undetected length "
          f"{kept['undetected_length'].iloc[0]:.2f} over {kept['n'].iloc[0]} trajectories")
    return kept["arm"].tolist()
