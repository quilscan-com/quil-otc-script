state_load() {
  local contents owner coin units op status rest
  ST_OWNER=() ST_COIN=() ST_UNITS=() ST_OP=() ST_STATUS=()
  [[ -e $STATE_FILE || -L $STATE_FILE ]] || return 0
  if [ ! -f "$STATE_FILE" ] || ! contents=$(cat -- "$STATE_FILE"); then state_failed read; fi
  while IFS=$'\t' read -r owner coin units op status rest; do
    [[ $coin =~ ^0x[[:xdigit:]]{64}$ && $units =~ ^[0-9]{1,19}$ ]] || continue
    case $status in pending|submitted|confirmed) ;; *) continue ;; esac
    if [ "$op" = - ]; then
      [ "$status" != submitted ] || continue
    else
      [ "$status" != pending ] && [[ $op =~ ^0x[[:xdigit:]]{64}$ ]] || continue
    fi
    if [[ $coin = *[A-F]* ]]; then coin=$(printf '%s' "$coin" | LC_ALL=C tr 'A-F' 'a-f'); fi
    ST_OWNER+=("$owner") ST_COIN+=("$coin") ST_UNITS+=("$units") ST_OP+=("$op") ST_STATUS+=("$status")
  done <<< "$contents"
}

state_write() (
  local lock="$STATE_FILE.lock" temp='' mkdir_error attempt
  mkdir -p -- "${STATE_FILE%/*}" || return 1
  for ((attempt = 0; ; attempt++)); do
    mkdir_error=$(LC_ALL=C mkdir -- "$lock" 2>&1) && break
    [[ $mkdir_error = *': File exists' ]] || return 1
    [ ! -d "$lock" ] || return 43
    [[ ! -e $lock && ! -L $lock ]] || return 1
    ((attempt == 0)) || return 43
  done
  trap '[ -z "$temp" ] || rm -f -- "${temp:?}"; rmdir -- "$lock"' EXIT
  trap 'exit 130' INT TERM HUP
  temp=$(mktemp "$STATE_FILE.XXXXXXXX") || return 1
  "$@" > "$temp" || return $?
  mv -f -- "$temp" "$STATE_FILE" || return 1
  temp=''
)

shield_state_row() {
  local coin=$1 units=$2 op=$3 status=$4 previous=$5 expected_op=$6 stamp
  if [[ -e $STATE_FILE || -L $STATE_FILE ]]; then
    [ -f "$STATE_FILE" ] || return 1
    SC=$coin SO=$expected_op SP=$previous LC_ALL=C awk -F '\t' '
      tolower($2) == ENVIRON["SC"] && ENVIRON["SP"] == "" { protected = 1; next }
      tolower($2) == ENVIRON["SC"] && $5 == ENVIRON["SP"] && $4 == ENVIRON["SO"] {
        found++
        next
      }
      { print }
      END {
        if (protected) exit 42
        if (ENVIRON["SP"] != "" && found != 1) exit 1
      }
    ' "$STATE_FILE" || return $?
  else
    [ -z "$previous" ] || return 1
  fi
  if [ "$status" != drop ]; then
    stamp=$(date -u '+%Y-%m-%dT%H:%M:%SZ') || return 1
    printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$WALLET" "$coin" "$units" "$op" "$status" "$stamp" || return 1
  fi
}

state_put() {
  local result=0
  [[ $WALLET != *[$'\t\n']* ]] || return 1
  state_write shield_state_row "$@" || result=$?
  if ((result == 43)); then state_lock_hint "$STATE_FILE.lock"; fi
  ((result == 0)) || return "$result"
  log "state: $1 $4 ($3)" ||
    say 'shield 记录已保存，但无法写入诊断日志。' 'The shield record was saved, but the script could not write the diagnostic log.' >&2
  return 0
}

state_lock_hint() {
  local lock=$1 remove
  printf -v remove 'rmdir -- %q' "$lock"
  if [ "$STATE_FILE" = "$TRANSFER_STATE" ]; then
    say "转账记录的写锁目录：$lock" "Transfer journal write lock: $lock" >&2
  else
    say "shield 记录的写锁目录：$lock" "Shield journal write lock: $lock" >&2
  fi
  say '关闭其他卖币脚本窗口。运行下面的命令查看进程，确认没有其他卖币脚本或 qclient 在运行。' \
    'Close the other seller script windows. Verify that no other seller script or qclient is running with the command below.' >&2
  printf '%s\n' "ps -axww -o pid,ppid,command | grep -E '[b]ash|[q]client'" >&2
  say "只有确认后才运行：$remove" "Only after checking, run: $remove" >&2
}

state_failed() {
  local id=${2:-}
  local -a message
  case $1 in
    read) message=('脚本无法读取 shield 记录，已停止。' 'The script could not read the shield records and stopped.') ;;
    start) message=('无法写入 shield 待核对记录，未发起这笔 shield。' 'The shield could not be recorded and was not started.') ;;
    *) message=('脚本无法更新 shield 记录。' 'The script could not update the shield record.') ;;
  esac
  fail "${message[@]}" "请保留本地记录。先核对链上结果，再考虑重试。如需帮助，请联系 ${CONTACT_EMAIL}。" \
    "Keep the local records. Check the on-chain result before retrying. For help, contact $CONTACT_EMAIL." "$id"
}

state_change() {
  local coin=$1 units=$2 event=$3 op=${4:--} previous='' expected_op=- status=$3 result=0
  case $event in
    start) status=pending ;;
    submitted) previous=pending ;;
    confirmed|rejected)
      previous=pending
      if [ "$op" != - ]; then previous=submitted; expected_op=$op; fi
      [ "$event" != rejected ] || status=drop ;;
  esac
  state_put "$coin" "$units" "$op" "$status" "$previous" "$expected_op" || result=$?
  case $result in
    0) return 0 ;;
    42)
      if [ "$event" = start ]; then
        say "币 $coin 已有 shield 记录，已跳过。" "Coin $coin already has a shield record. Skipping it."
        return 42
      fi ;;
  esac
  state_failed "$event" "$op"
}

lock_coins() {
  local i j
  LOCK=()
  state_load
  for ((i = 0; i < ${#LEGACY_ADDR[@]}; i++)); do
    LOCK[i]=''
    for ((j = 0; j < ${#ST_COIN[@]}; j++)); do
      [ "${ST_COIN[j]}" != "${LEGACY_ADDR[i]}" ] || LOCK[i]=${ST_STATUS[j]}
    done
  done
}

free_coins() {
  local i
  FREE_COUNT=0 FREE_UNITS=0 WAITING=0 SHOWN=0
  for ((i = 0; i < ${#LEGACY_ADDR[@]}; i++)); do
    case ${LOCK[i]:-} in
      pending|submitted) WAITING=$((WAITING + 1)) ;;
      confirmed) SHOWN=$((SHOWN + 1)) ;;
      *) FREE_COUNT=$((FREE_COUNT + 1)) FREE_UNITS=$((FREE_UNITS + LEGACY_UNITS[i])) ;;
    esac
  done
}

check_inclusion() {
  local op=$1 limit=$2 start=$SECONDS wait kind=check status
  case ${3:-} in
    shield) kind=shield-check ;;
    transfer) if ((limit > 0)); then kind=transfer-check; fi ;;
  esac
  while :; do
    wait=$((limit - (SECONDS - start)))
    [ "$kind" != transfer-check ] || wait=$limit
    ((wait > 0)) || wait=0
    status=0
    run_wait "$kind" wallet_token inclusion "$op" --wait "$wait" || status=$?
    if { [ "$kind" != transfer-check ] || ((status == 0)); } &&
        LC_ALL=C grep -Eq '^The operation committed in GLOBAL frame [0-9]+\.$' <<< "$OUTPUT"; then
      RESULT=confirmed
    elif printf '%s\n' "$OUTPUT" | LC_ALL=C grep -q '^Error: the operation was rejected by the global commit'; then
      RESULT=rejected
    elif printf '%s\n' "$OUTPUT" | LC_ALL=C grep -Eiq "^error: (unrecognized|unexpected|invalid) (subcommand|argument) .?inclusion"; then
      RESULT=unsupported
    elif [[ ${3:-} != transfer ]] || LC_ALL=C grep -Eq \
      '^Error: the operation is not committed after [0-9]+ s([ .(:]|$)|^Not decided yet: (GLOBAL head [0-9]+ has no decision for this operation\.$|the operation is not committed after 0 s([ (:]|$))' <<< "$OUTPUT"; then
      RESULT=pending
    elif LC_ALL=C grep -Fxq 'Error: could not open the wallet configuration' <<< "$OUTPUT"; then
      RESULT='config-error'
    else
      RESULT=query-error
    fi
    log "inclusion $op: $RESULT"
    if ((WAIT_STOPPED)) || [ "$kind" = transfer-check ]; then return 0; fi
    [ "$RESULT" = pending ] && ((SECONDS - start + INCLUSION_POLL_SECONDS < limit)) || return 0
    sleep "$INCLUSION_POLL_SECONDS"
  done
}

say_rejected() {
  say '网络拒绝了这笔 shield：没有扣币，也没有扣手续费。这笔币回到可选列表，可以重新勾选再试。' \
    'The network rejected this shield. No coins were spent and no fee was charged. The coin is back in the list, and you can select it again.'
}

say_unsupported() {
  say "这版 qclient（${QCLIENT_VERSION}）不能按操作编号查结果，因为它没有 token inclusion 命令。把 qclient 升级到 ${MIN_QCLIENT} 或更新的版本，再重新运行脚本。" \
    "This qclient version ($QCLIENT_VERSION) cannot look up a result by operation ID, because it has no token inclusion command. Upgrade qclient to $MIN_QCLIENT or newer, then run the script again."
}

pending_exit() {
  local op=$1 waited=$2
  printf '\n'
  if [ "$RESULT" = unsupported ]; then
    say_unsupported
  else
    say "等了 $(duration_text "$waited")，这笔 shield 还没有结果。" \
      "After $(duration_text "$waited"), the outcome of this shield is still unknown."
  fi
  show_tail
  say "脚本已记下这笔（操作编号 ${op}）。先不要重试，也不要自己再 shield 这笔币。" \
    "The script saved this shield (operation ID $op). Do not retry it, and do not shield this coin again yourself."
  say '过 30 分钟左右重新运行脚本，脚本会先查这笔。' 'Run the script again in about 30 minutes. The script will check this shield first.'
  log "shield pending, exit: $op"
  exit 0
}

unknown_shield() {
  say "没有操作编号，币 $1 仍锁定。请先核对链上结果，暂时不要重试。如需帮助，请联系 ${CONTACT_EMAIL}。" \
    "No operation ID is available. Coin $1 remains locked. Check the on-chain result before retrying. For help, contact $CONTACT_EMAIL."
  explain_pending_recovery "$1"
}

explain_pending_recovery() {
  say "本地记账文件：${STATE_FILE}。若能确认这次未启动 qclient shield，请关闭其他卖币脚本，备份文件，再仅移除币 $1 的对应 pending 行。无法确认时，请保留记录并联系 ${CONTACT_EMAIL}。" \
    "Local journal: $STATE_FILE. If you can verify that qclient shield did not start, close the other seller scripts, back up this file, then remove only the matching pending row for coin $1. If unsure, keep the row and contact $CONTACT_EMAIL."
}

recheck_shields() {
  local j address
  state_load
  for ((j = 0; j < ${#ST_COIN[@]}; j++)); do
    if [ "${ST_OWNER[j]}" != "$WALLET" ]; then
      address=''
      for address in "${LEGACY_ADDR[@]}"; do
        [ "$address" != "${ST_COIN[j]}" ] || break
      done
      [ "$address" = "${ST_COIN[j]}" ] || continue
    fi
    if [ "${ST_STATUS[j]}" = pending ]; then
      unknown_shield "${ST_COIN[j]}"
      continue
    fi
    [ "${ST_STATUS[j]}" = submitted ] || continue
    say "上次 shield 的一笔（$(fmt_quil "${ST_UNITS[j]}") QUIL）还没有结果。脚本先查这笔…" \
      "A shield from your last run ($(fmt_quil "${ST_UNITS[j]}") QUIL) has no result yet. Checking it first…"
    check_inclusion "${ST_OP[j]}" 0
    case $RESULT in
      confirmed)
        state_change "${ST_COIN[j]}" "${ST_UNITS[j]}" confirmed "${ST_OP[j]}"
        done_line '这笔 shield 链上已确认。' 'This shield is confirmed on-chain.' ;;
      rejected)
        state_change "${ST_COIN[j]}" "${ST_UNITS[j]}" rejected "${ST_OP[j]}"
        say_rejected ;;
      unsupported) say_unsupported ;;
      *) say '还没有结果。脚本下次运行时再查。在那之前，这笔币不能再勾选。' \
        'No result yet. The script checks again the next time it runs. Until then, you cannot select this coin.' ;;
    esac
  done
  lock_coins
}

committed() {
  local expected="^The $1 committed in GLOBAL frame [0-9]+\.$"
  [ "$1" != shield ] || expected='^The shield( of [0-9]+ base units)? to .+ committed in GLOBAL frame [0-9]+\.$'
  [ "$1" != transfer ] || expected='^[[:space:]]*The transfer committed in GLOBAL frame [0-9]+\.[[:space:]]*$'
  printf '%s\n' "$OUTPUT" | LC_ALL=C grep -Eq "$expected"
}

check_command() {
  if [[ $WALLET != "$HOME/"* && ( -z $LOG_HOME_P || $WALLET != "$LOG_HOME_P/"* ) ]]; then
    printf 'sudo '
  fi
  printf 'qclient --signature-check=false token balance --config %q --public-rpc' "$WALLET"
}

