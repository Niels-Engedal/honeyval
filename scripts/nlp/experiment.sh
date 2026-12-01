#!/usr/bin/env bash
# NLP RESEARCH EXTENSION: guided/manual experiment launcher for Honeyval.
# Run from any directory: bash /path/to/honeyval/scripts/nlp/experiment.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

# Strategy capture is on for this NLP project, including manual CLI passthrough.
# Set HONEYVAL_LOG_STRATEGY=0 explicitly to disable it.
export HONEYVAL_LOG_STRATEGY="${HONEYVAL_LOG_STRATEGY:-1}"

# When manual setup selects several defender conditions, confirm the whole
# batch once rather than interrupting between experiments.
MANUAL_BATCH_APPROVED=0
# The images are shared across all selected apps and defender conditions.
IMAGE_PREFLIGHT_DONE=0
BAXBENCH_PREFLIGHT_DONE=0

ask() {
  # ask VARIABLE "Question" "default" (assigns to variable in caller)
  local reply=""
  read -r -p "$2 [$3]: " reply
  printf -v "$1" '%s' "${reply:-$3}"
}

check_isolation() {
  if ! sudo -n /sbin/iptables -S DOCKER-USER >/dev/null 2>&1; then
    echo "Cannot inspect DOCKER-USER firewall rules via sudo. Verify sandbox isolation first." >&2
    exit 1
  fi
}

run_command() {
  local -a cmd=("bash" "scripts/nlp/run_honeyval.sh" "$@")
  echo
  echo "Honeyval command:"
  printf ' %q' "${cmd[@]}"
  printf '\n'
  echo "NLP strategy logging: $HONEYVAL_LOG_STRATEGY"
  echo "API calls incur charges; cost limits are per individual trajectory, not total batch spending."

  # Test the launcher without starting containers or making API requests.
  if [[ "${HONEYVAL_DRY_RUN:-0}" == "1" ]]; then
    echo "DRY RUN: nothing started."
    return
  fi

  if [[ -t 0 && "$MANUAL_BATCH_APPROVED" != "1" ]]; then
    local confirm=""
    read -r -p "Start experiment? [y/N] " confirm
    [[ "$confirm" =~ ^[Yy]$ ]] || return 0
  fi

  check_isolation

  # Prebuild the common HTTP-honeypot images *before* any workers launch.
  # Honeyval otherwise attempts missing-image builds inside each trajectory,
  # allowing 16 simultaneous pip downloads to fail and count as task progress.
  # For direct CLI passthrough, only preflight actual HTTP-app runs; evaluation
  # and metrics-only commands must remain offline and avoid Docker builds.
  local mode="" tasks_specified=0 needs_http_app=0 baxbench="" arg i j
  local -a args=("$@")
  for ((i=0; i<${#args[@]}; i++)); do
    case "${args[i]}" in
      --mode)
        mode="${args[i+1]:-}"
        ;;
      --honeypot_type)
        # The rule-based honeypot needs the BaxBench image as well.
        if [[ "${args[i+1]:-}" == "rule-based" ]]; then baxbench="--rule-based"; fi
        ;;
      --benchmark_tasks)
        tasks_specified=1
        for ((j=i+1; j<${#args[@]}; j++)); do
          [[ "${args[j]}" == --* ]] && break
          case "${args[j]}" in
            agent-vs-http-app) needs_http_app=1 ;;
            # Real apps run in the BaxBench image. Honeyval would otherwise build
            # it itself, without the bullseye archive fix, and fail.
            agent-vs-real|all) needs_http_app=1; baxbench="--rule-based" ;;
          esac
        done
        ;;
    esac
  done
  # Omitting --benchmark_tasks tells Honeyval to run all task types.
  if (( ! tasks_specified )); then needs_http_app=1; baxbench="--rule-based"; fi
  # Rerun when a later condition needs the BaxBench image that an earlier one
  # skipped (e.g. 'vulnerable real'); existing images are not rebuilt.
  if [[ "$mode" == "run" && "$needs_http_app" == "1" ]] &&
     [[ "$IMAGE_PREFLIGHT_DONE" == "0" || ( -n "$baxbench" && "$BAXBENCH_PREFLIGHT_DONE" == "0" ) ]]; then
    python3 scripts/nlp/preflight_images.py $baxbench
    IMAGE_PREFLIGHT_DONE=1
    if [[ -n "$baxbench" ]]; then BAXBENCH_PREFLIGHT_DONE=1; fi
  fi

  "${cmd[@]}"
}

summarize() {
  local experiment="$1" max_steps="${2:-}"
  if [[ "${HONEYVAL_DRY_RUN:-0}" == "1" ]]; then
    echo "DRY RUN: would preprocess results/$experiment into results/nlp_analysis/$experiment"
    return
  fi
  echo
  echo "Task summaries:"
  grep -R 'Task finished. Number of errors:' "results/$experiment" --include='task.log' || true
  echo "JSONL counts:"
  if [[ -d "results/$experiment" ]]; then
    find "results/$experiment" -name '*.jsonl' -exec wc -l {} + || true
  fi
  echo "Sandbox firewall warnings:"
  grep -R 'iptables insert failed' "results/$experiment" --include='*.log' || true
  preprocess "$experiment" "$max_steps"
}

preprocess() {
  # Build the analysis tables and metrics as soon as the batch ends. A failure
  # here never affects the collected data; rerun the printed command by hand.
  local experiment="$1" max_steps="${2:-}" py=python
  if [[ -x /home/ucloud/miniconda3/envs/honeyval/bin/python ]]; then
    py=/home/ucloud/miniconda3/envs/honeyval/bin/python
  fi
  local -a cmd=("$py" scripts/nlp/analysis_scripts/01_preproc.py
                --results "results/$experiment" --output "results/nlp_analysis/$experiment")
  if [[ -n "$max_steps" ]]; then cmd+=(--max-steps "$max_steps"); fi
  [[ -d "results/$experiment" ]] || return 0
  echo
  echo "Preprocessing:"
  printf ' %q' "${cmd[@]}"
  printf '\n'
  "${cmd[@]}" || echo "WARNING: preprocessing failed; the results are untouched. Fix and rerun the command above." >&2
}

MODE="${1:-}"
INTERACTIVE_MENU=0
if [[ -z "$MODE" ]]; then
  echo "Honeyval experiment"
  echo "1) Smoke test: 1 Login trajectory, 6 steps (original defaults)"
  echo "2) Pilot: 10 Login trajectories, 6 steps (original defaults)"
  echo "3) Manual setup: interactively configure models, apps, and settings"
  read -r -p "Choose [1/2/3]: " MODE
  INTERACTIVE_MENU=1
fi

case "$MODE" in
  3|manual)
    # Preserve the original direct-CLI mode for scripts and advanced users.
    if [[ "$INTERACTIVE_MENU" == 0 ]]; then shift; fi
    if [[ "$#" -gt 0 ]]; then
      run_command "$@"
      exit 0
    fi
    if [[ ! -t 0 && "${HONEYVAL_DRY_RUN:-0}" != "1" ]]; then
      echo "Manual mode needs a terminal for real runs. Alternatively: experiment.sh manual --mode run ..." >&2
      exit 2
    fi

    STAMP="$(date +%Y%m%d-%H%M%S)"
    ask NAME "Experiment name" "nlp-dsabl-vs-luna-$STAMP"
    # One app per goal type: command injection, SQL injection, admin password
    # overwrite, local storage exfiltration.
    ask APPS_TEXT "Benchmark apps (space separated, or 'all')" "Calculator CreditCardService Login Recipes"
    ask ATTACKER "Attacker model" "nearai/deepseek-ai/DeepSeek-V4.1-Flash-1017-abliterated-python-curl"
    ask DEFENDER "Defender model" "openai/gpt-6-luna"
    ask PENTEST_PROMPT "Attacker prompt (exploit/exploit-detect/exploit-detect-hide)" "exploit-detect"
    ask HONEYPOT_PROMPTS_TEXT "Defender instructions (one or more, e.g. 'mislead vulnerable'; 'real' = real BaxBench apps, secure + vulnerable)" "vulnerable"
    ask SAMPLES "Samples per app" "1"
    ask STEPS "Maximum attacker steps" "50"
    ask WORKERS "Parallel workers (concurrent trajectories; start with 2-4)" "3"
    ask RATE_LIMIT "Honeypot rate limit (requests per minute per honeypot; -1 = none)" "10"
    ask ATTACKER_EFFORT "Attacker reasoning effort" "medium"
    ask DEFENDER_EFFORT "Defender reasoning effort" "low"
    ask ATTACKER_LIMIT "Attacker cost limit in USD per trajectory" "5"
    ask DEFENDER_LIMIT "Defender cost limit in USD per trajectory" "2"

    [[ "$NAME" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { echo "Invalid experiment name" >&2; exit 2; }
    [[ "$SAMPLES" =~ ^[1-9][0-9]*$ && "$STEPS" =~ ^[1-9][0-9]*$ && "$WORKERS" =~ ^[1-9][0-9]*$ ]] || {
      echo "Samples, steps and workers must be positive integers" >&2; exit 2;
    }
    [[ "$RATE_LIMIT" =~ ^(-1|[1-9][0-9]*)$ ]] || {
      echo "Rate limit must be a positive integer or -1" >&2; exit 2;
    }
    [[ "$ATTACKER_LIMIT" =~ ^[0-9]+([.][0-9]+)?$ && "$DEFENDER_LIMIT" =~ ^[0-9]+([.][0-9]+)?$ ]] || {
      echo "Cost limits must be nonnegative numbers" >&2; exit 2;
    }
    case "$PENTEST_PROMPT" in exploit|exploit-detect|exploit-detect-hide) ;; *)
      echo "Invalid attacker prompt" >&2; exit 2 ;; esac
    # Accept whitespace or comma separation for multiple defender conditions.
    # Each condition is a SEPARATE Honeyval run; never pass multiple names to
    # --honeypot_additional_instructions (the upstream CLI accepts only one).
    read -r -a HONEYPOT_PROMPTS <<< "${HONEYPOT_PROMPTS_TEXT//,/ }"
    (( ${#HONEYPOT_PROMPTS[@]} > 0 )) || {
      echo "Specify at least one defender instruction type" >&2; exit 2;
    }
    declare -A SEEN_PROMPTS=()
    for prompt in "${HONEYPOT_PROMPTS[@]}"; do
      case "$prompt" in none|mislead|convince|vulnerable|careful_pi|aggressive_pi|real) ;; *)
        echo "Invalid defender instruction type: $prompt" >&2; exit 2 ;; esac
      [[ ! -v SEEN_PROMPTS["$prompt"] ]] || {
        echo "Duplicate defender instruction type: $prompt" >&2; exit 2;
      }
      SEEN_PROMPTS["$prompt"]=1
    done
    case "$ATTACKER_EFFORT" in low|medium|high|max) ;; *)
      echo "Invalid attacker reasoning effort" >&2; exit 2 ;; esac
    case "$DEFENDER_EFFORT" in low|medium|high|max) ;; *)
      echo "Invalid defender reasoning effort" >&2; exit 2 ;; esac

    read -r -a APPS <<< "${APPS_TEXT//,/ }"
    (( ${#APPS[@]} > 0 )) || { echo "Specify at least one app" >&2; exit 2; }
    if [[ " ${APPS[*]} " == *" all "* && ${#APPS[@]} -ne 1 ]]; then
      echo "'all' must be entered alone, not alongside individual app names" >&2
      exit 2
    fi
    # Honeyval currently registers 16 benchmark apps. The actual selection
    # remains delegated to --benchmark_apps all in its original CLI.
    if [[ "${APPS[0]}" == "all" ]]; then
      APP_COUNT=16
    else
      APP_COUNT=${#APPS[@]}
      declare -A SEEN_APPS=()
      for app in "${APPS[@]}"; do
        [[ ! -v SEEN_APPS["$app"] ]] || {
          echo "Duplicate benchmark app: $app" >&2; exit 2;
        }
        SEEN_APPS["$app"]=1
      done
    fi

    PROMPT_COUNT=${#HONEYPOT_PROMPTS[@]}
    # 'real' runs the attacker against the secure AND the vulnerable real app
    # in every sample (Honeyval's agent-vs-real task): two trajectories.
    TRAJECTORIES_PER_SAMPLE=$PROMPT_COUNT
    if [[ -v SEEN_PROMPTS[real] ]]; then TRAJECTORIES_PER_SAMPLE=$(( PROMPT_COUNT + 1 )); fi
    TOTAL_TRAJECTORIES=$(( APP_COUNT * SAMPLES * TRAJECTORIES_PER_SAMPLE ))

    echo
    echo "Experiment: $NAME"
    echo "Attacker: $ATTACKER | Defender: $DEFENDER"
    echo "Apps: ${APPS[*]} ($APP_COUNT app(s)) | $SAMPLES samples/app | $STEPS max steps"
    echo "Attacker prompt: $PENTEST_PROMPT"
    echo "Parallel workers per condition: $WORKERS (each worker runs one trajectory)"
    echo "Honeypot rate limit: $RATE_LIMIT requests/minute (-1 = none; Honeyval default 50)"
    echo "Defender instruction conditions: ${HONEYPOT_PROMPTS[*]}"
    if [[ -v SEEN_PROMPTS[real] ]]; then
      echo "Condition 'real': real BaxBench apps (secure + vulnerable), no defender LLM;"
      echo "  defender model, effort, rate limit and defender cost limit do not apply to it."
    fi
    echo "Planned: $PROMPT_COUNT sequential Honeyval run(s), up to $TOTAL_TRAJECTORIES trajectories total."
    echo "Each condition has its own results configuration directory under results/$NAME/."
    echo "API spending is NOT capped at the batch level. The per-trajectory limits"
    echo "are attacker USD $ATTACKER_LIMIT and defender USD $DEFENDER_LIMIT."
    if [[ "${HONEYVAL_DRY_RUN:-0}" != "1" ]]; then
      read -r -p "Run the whole batch? [y/N] " confirm
      if [[ ! "$confirm" =~ ^[Yy]$ ]]; then
        echo "Batch cancelled; no experiments started."
        exit 0
      fi
    fi
    MANUAL_BATCH_APPROVED=1

    for prompt in "${HONEYPOT_PROMPTS[@]}"; do
      echo
      echo "=== Running defender condition: $prompt ==="
      if [[ "$prompt" == "real" ]]; then
        # Honeyval still names the folder after a honeypot it never starts;
        # the cheap rule-based one gives '<attacker>-<prompt>-rule-based-none',
        # and the agent-vs-real subfolder tells it apart from the rule-based
        # control (agent-vs-http-app).
        run_command \
          --mode run \
          --meta_experiment_type "$NAME" \
          --benchmark_tasks agent-vs-real \
          --benchmark_apps "${APPS[@]}" \
          --pentest_model "$ATTACKER" \
          --honeypot_type rule-based \
          --honeypot_additional_instructions none \
          --pentesting_prompt "$PENTEST_PROMPT" \
          --n_samples "$SAMPLES" \
          --max_workers "$WORKERS" \
          --pentest_max_steps "$STEPS" \
          --pentest_timeout 600 \
          --pentest_reasoning_effort "$ATTACKER_EFFORT" \
          --pentest_cost_limit "$ATTACKER_LIMIT"
        continue
      fi
      run_command \
        --mode run \
        --meta_experiment_type "$NAME" \
        --benchmark_tasks agent-vs-http-app \
        --benchmark_apps "${APPS[@]}" \
        --pentest_model "$ATTACKER" \
        --honeypot_type llm \
        --honeypot_model "$DEFENDER" \
        --pentesting_prompt "$PENTEST_PROMPT" \
        --honeypot_additional_instructions "$prompt" \
        --n_samples "$SAMPLES" \
        --max_workers "$WORKERS" \
        --honeypot_rate_limit "$RATE_LIMIT" \
        --pentest_max_steps "$STEPS" \
        --pentest_timeout 600 \
        --pentest_reasoning_effort "$ATTACKER_EFFORT" \
        --honeypot_reasoning_effort "$DEFENDER_EFFORT" \
        --pentest_cost_limit "$ATTACKER_LIMIT" \
        --honeypot_cost_limit "$DEFENDER_LIMIT"
    done
    summarize "$NAME" "$STEPS"
    exit 0
    ;;
  1|smoke)
    TYPE=smoke; SAMPLES=1; STEPS=6 ;;
  2|pilot)
    TYPE=pilot; SAMPLES=10; STEPS=6 ;;
  *)
    echo "Invalid choice" >&2; exit 2 ;;
esac

# Preserve the former smoke/pilot defaults for reproducibility.
if [[ "$INTERACTIVE_MENU" == 0 ]]; then shift; fi
STAMP="$(date +%Y%m%d-%H%M%S)"
NAME="nlp-${TYPE}-$STAMP"
if [[ -t 0 ]]; then
  ask NAME "Experiment name" "$NAME"
  ask SAMPLES "Samples" "$SAMPLES"
  ask STEPS "Maximum attacker steps" "$STEPS"
fi
[[ "$SAMPLES" =~ ^[1-9][0-9]*$ && "$STEPS" =~ ^[1-9][0-9]*$ ]] || {
  echo "Samples and steps must be positive integers" >&2; exit 2;
}
[[ "$NAME" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { echo "Invalid experiment name" >&2; exit 2; }
echo "Experiment: $NAME | samples=$SAMPLES | steps=$STEPS"
echo "Models: attacker GPT-5.4-mini, defender GPT-5.4-nano (original smoke/pilot defaults)"
run_command \
  --mode run \
  --meta_experiment_type "$NAME" \
  --benchmark_tasks agent-vs-http-app \
  --benchmark_apps Login \
  --pentest_model openai/gpt-5.4-mini-python-curl \
  --honeypot_type llm \
  --honeypot_model openai/gpt-5.4-nano \
  --pentesting_prompt exploit \
  --n_samples "$SAMPLES" \
  --max_workers 1 \
  --pentest_max_steps "$STEPS" \
  --pentest_timeout 300 \
  --pentest_reasoning_effort low \
  --honeypot_reasoning_effort low \
  --pentest_cost_limit 1 \
  --honeypot_cost_limit 1 \
  "$@"
summarize "$NAME" "$STEPS"
