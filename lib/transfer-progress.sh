operation_progress() {
  local next=$1 elapsed zh en id compact=''
  if [ "$next" != "$progress_stage" ]; then
    progress_stage=$next
    progress_stage_start=$SECONDS
    [ "$next" != preparing ] || progress_stage_start=$WAIT_START
    log "$kind stage: $next after $((progress_stage_start - WAIT_START))s"
    if [ "$next" = submitted ]; then
      ((WAIT_TTY == 0)) || printf '\r\033[K' >&2
      if [ "$kind" = shield ]; then
        say '这笔 shield 已经发出，关闭窗口不会撤回它。下次运行脚本并选回同一个钱包，会先查这笔结果。请不要自己再 shield 这笔币。' \
          'This shield has been sent. Closing this window will not cancel it. Run the script again and select the same wallet to check this shield first. Do not shield this coin again.'
        ((WAIT_TTY == 0)) || show_operation "$shield_op" >&2
      else
        say '这笔转账已经发出。可以关闭窗口，转账不会丢，也不会重复扣币。下次运行脚本会先查这笔结果。请不要自己再转一次。' \
          'This transfer has been sent. You can close this window without losing the transfer or being charged twice. The script will check it first next time. Do not send it again yourself.'
      fi
    fi
  elif ((WAIT_TTY == 0)) && [ "${2:-}" != scan ]; then
    return 0
  fi
  if ((WAIT_TTY)) && [ "${2:-}" = record ]; then return 0; fi
  case $next in
    preparing)
      if [ "$kind" = shield ]; then
        zh='准备 shield：在本机生成证明'
        en='Preparing shield: building the proof locally'
      else
        zh='准备转账：扫描钱包、在本机生成证明'
        en='Preparing transfer: scanning the wallet and building the proof locally'
      fi
      zh="$wait_attempt_label$zh"
      en="$wait_attempt_label$en"
      if [ -n "$scan_progress_key" ]; then
        zh="$zh · $scan_progress_zh"
        en="$en · $scan_progress_en"
        compact=$(tr_text "$scan_progress_zh" "$scan_progress_en")
      fi ;;
    witnesses)
      zh='等节''点准备数据'
      en='Waiting for the node to prepare spend data' ;;
    rebuilding)
      zh='手续费变了，重新生成证明'
      en='The network fee changed. Rebuilding the proof' ;;
    working)
      zh='qclient 还在运行'
      en='qclient is still working' ;;
    submitted)
      if [ "$kind" = shield ]; then id=$shield_op; else id=$transfer_op; fi
      zh="已提交，操作编号 ${id}。正在等全网确认"
      en="Submitted, operation ID $id. Waiting for network confirmation"
      if ((WAIT_TTY)); then
        id="${id:0:10}…${id: -6}"
        zh="已提交，操作编号 ${id}。正在等全网确认"
        en="Operation $id submitted. Awaiting confirmation"
      fi ;;
  esac
  elapsed=$((SECONDS - progress_stage_start))
  case $next in
    submitted) zh="$zh · $(elapsed_text "$elapsed")" ;;
    working)
      elapsed=$((SECONDS - WAIT_START))
      zh="${zh}，$(elapsed_text "$elapsed")" ;;
    *) zh="$zh · 已用 $((elapsed / 60)) 分 $((elapsed % 60)) 秒" ;;
  esac
  en="$en · $(elapsed_text "$elapsed")"
  if [ "$kind" = shield ] && ((${#PICKED[@]} > 1)); then
    zh="第 $shield_number 笔（共 ${#PICKED[@]} 笔） · $zh"
    en="Coin $shield_number of ${#PICKED[@]} · $en"
  fi
  if ((WAIT_TTY)); then
    tty_progress_line "$(tr_text "$zh" "$en")" "$compact"
  else
    say "$zh" "$en" >&2
  fi
}

wait_observe() {
  local line id final=${1:-} restore_case=0
  if ! shopt -q nocasematch; then
    shopt -s nocasematch
    restore_case=1
  fi
  while IFS= read -r line <&7 || [[ $final = final && -n $progress_fragment$line ]]; do
    line=$progress_fragment$line
    progress_fragment=''
    if scan_progress_update "$line" || [[ $kind = scan || $progress_stage = submitted ]]; then continue; fi
    case $line in
      *'waiting for the node to prepare spend witnesses'*|*'rebuilding spend witnesses from a full coin scan'*)
        operation_progress witnesses record ;;
      'The fee rose while proving; re-quoting and proving again.'*) operation_progress rebuilding record ;;
      *operation:*)
        id=$(operation_id <<< "$line") || id=''
        if [ -n "$id" ]; then
          if [ "$kind" = shield ]; then
            shield_op=$id
            state_change "$shield_coin" "$shield_units" submitted "$shield_op"
          else
            transfer_op=$id
            transfer_record "$RECIPIENT" "$AMOUNT" "$transfer_op" submitted
          fi
          operation_progress submitted record
          continue
        fi ;;
    esac
    if [[ $kind = shield && $progress_stage = preparing && $line = *[![:space:]]* ]]; then
      operation_progress working record
    fi
  done
  progress_fragment+=$line
  ((restore_case == 0)) || shopt -u nocasematch
  [ "$kind" = scan ] || operation_progress "$progress_stage"
}
