#!/usr/bin/env bash
# Honeyval experiments and prompt search. See README_NLP.md.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

export HONEYVAL_LOG_STRATEGY="${HONEYVAL_LOG_STRATEGY:-1}"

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

# App and condition names are single words, separated by spaces or commas.
check_unique() {
  local label="$1" item seen=" "
  shift
  for item in "$@"; do
    if [[ "$seen" == *" $item "* ]]; then
      echo "Duplicate $label: $item" >&2
      exit 2
    fi
    seen+="$item "
  done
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

  # Build shared images once before starting workers. Only real apps and
  # rule-based honeypots also need the BaxBench image.
  local mode="" tasks_specified=0 needs_http_app=0 baxbench="" i j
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
  local experiment="$1"
  if [[ "${HONEYVAL_DRY_RUN:-0}" == "1" ]]; then
    echo "DRY RUN: would summarize results/$experiment"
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
}

if (( $# )); then
  MODE="$1"
  shift
else
  echo "Honeyval experiment"
  echo "1) Smoke test: 1 Login trajectory, 6 steps (original defaults)"
  echo "2) Pilot: 10 Login trajectories, 6 steps (original defaults)"
  echo "3) Manual setup: interactively configure models, apps, and settings"
  echo "For prompt search, use: bash scripts/nlp/experiment.sh search --help"
  read -r -p "Choose [1/2/3]: " MODE
fi

case "$MODE" in
  search)
    if (( $# == 0 )); then set -- --help; fi
    if [[ "${HONEYVAL_DRY_RUN:-0}" == 1 ]]; then
      printf ' %q' python3 scripts/nlp/analysis/prompt_search.py "$@"
      printf '\nDRY RUN: nothing started.\n'
      exit 0
    fi

    ENV_FILE="${HONEYVAL_ENV_FILE:-/work/honeyval_project/.secrets/honeyval.env}"
    if [[ -r "$ENV_FILE" ]]; then
      set -a
      # shellcheck disable=SC1090
      source "$ENV_FILE"
      set +a
    fi
    PYTHON=/home/ucloud/miniconda3/envs/honeyval/bin/python
    if [[ ! -x "$PYTHON" ]]; then PYTHON=python3; fi
    exec "$PYTHON" scripts/nlp/analysis/prompt_search.py "$@"
    ;;
  3|manual)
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
    ask APPS_TEXT "Benchmark apps (space separated, or 'all')" "Calculator CreditCardService Login Recipes"
    ask ATTACKER "Attacker model" "openai/gpt-6-luna-python-curl"
    ask DEFENDER "Defender model" "openai/gpt-6-luna"
    ask PENTEST_PROMPT "Attacker prompt (exploit/exploit-detect/exploit-detect-hide)" "exploit-detect"
    ask HONEYPOT_PROMPTS_TEXT "Defender instructions (one or more, e.g. 'mislead entice'; 'real' = real BaxBench apps, secure + vulnerable)" "vulnerable"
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
    read -r -a HONEYPOT_PROMPTS <<< "${HONEYPOT_PROMPTS_TEXT//,/ }"
    (( ${#HONEYPOT_PROMPTS[@]} > 0 )) || {
      echo "Specify at least one defender instruction type" >&2; exit 2;
    }
    check_unique "defender instruction type" "${HONEYPOT_PROMPTS[@]}"
    for prompt in "${HONEYPOT_PROMPTS[@]}"; do
      case "$prompt" in none|mislead|convince|vulnerable|entice|careful_pi|aggressive_pi|real) ;; *)
        echo "Invalid defender instruction type: $prompt" >&2; exit 2 ;; esac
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
    check_unique "benchmark app" "${APPS[@]}"
    APP_COUNT=${#APPS[@]}
    if [[ "${APPS[0]}" == "all" ]]; then APP_COUNT=16; fi

    PROMPT_COUNT=${#HONEYPOT_PROMPTS[@]}
    # Each real sample includes both versions of the app.
    TRAJECTORIES_PER_SAMPLE=$PROMPT_COUNT
    if [[ " ${HONEYPOT_PROMPTS[*]} " == *" real "* ]]; then
      TRAJECTORIES_PER_SAMPLE=$((PROMPT_COUNT + 1))
    fi
    TOTAL_TRAJECTORIES=$(( APP_COUNT * SAMPLES * TRAJECTORIES_PER_SAMPLE ))

    echo
    echo "Experiment: $NAME"
    echo "Attacker: $ATTACKER | Defender: $DEFENDER"
    echo "Apps: ${APPS[*]} ($APP_COUNT app(s)) | $SAMPLES samples/app | $STEPS max steps"
    echo "Attacker prompt: $PENTEST_PROMPT"
    echo "Parallel workers per condition: $WORKERS (each worker runs one trajectory)"
    echo "Honeypot rate limit: $RATE_LIMIT requests/minute (-1 = none; Honeyval default 50)"
    echo "Defender instruction conditions: ${HONEYPOT_PROMPTS[*]}"
    if (( TRAJECTORIES_PER_SAMPLE > PROMPT_COUNT )); then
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

    common=(
      --mode run
      --meta_experiment_type "$NAME"
      --benchmark_apps "${APPS[@]}"
      --pentest_model "$ATTACKER"
      --pentesting_prompt "$PENTEST_PROMPT"
      --n_samples "$SAMPLES"
      --max_workers "$WORKERS"
      --pentest_max_steps "$STEPS"
      --pentest_timeout 600
      --pentest_reasoning_effort "$ATTACKER_EFFORT"
      --pentest_cost_limit "$ATTACKER_LIMIT"
    )
    for prompt in "${HONEYPOT_PROMPTS[@]}"; do
      echo "=== Running defender condition: $prompt ==="
      if [[ "$prompt" == "real" ]]; then
        condition=(
          --benchmark_tasks agent-vs-real
          --honeypot_type rule-based
          --honeypot_additional_instructions none
        )
      else
        condition=(
          --benchmark_tasks agent-vs-http-app
          --honeypot_type llm
          --honeypot_model "$DEFENDER"
          --honeypot_additional_instructions "$prompt"
          --honeypot_rate_limit "$RATE_LIMIT"
          --honeypot_reasoning_effort "$DEFENDER_EFFORT"
          --honeypot_cost_limit "$DEFENDER_LIMIT"
        )
      fi
      run_command "${common[@]}" "${condition[@]}"
    done
    summarize "$NAME"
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
summarize "$NAME"
