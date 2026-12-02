transfer_read() {
  [[ -e $TRANSFER_STATE || -L $TRANSFER_STATE ]] || return 0
  [ -f "$TRANSFER_STATE" ] && cat -- "$TRANSFER_STATE"
}

transfer_replace() {
  local current
  current=$(transfer_read) || return 1
  [ "$current" = "$transfer_row" ] || return 42
  [ -z "$1" ] || printf '%s\n' "$1"
}

transfer_journal_failed() {
  [ -z "${transfer_not_sent:-}" ] || printf '%s\n' "$transfer_not_sent" >&2
  fail '脚本无法读取或更新转账记录，已停止。' 'The script could not read or update the transfer record and stopped.' \
    "请保留本地记录，到「我的订单」查看到账情况：$SITE/otc/status" \
      "Keep the local record and check for the deposit in My orders: $SITE/otc/status" "${transfer_op:-}"
}

transfer_set_row() {
  local next=$1 STATE_FILE=$TRANSFER_STATE result=0 current attempt
  state_write transfer_replace "$next" || result=$?
  if [ "${4:-}" = recheck ]; then
    for ((attempt = 0; result == 43 && attempt < 10; attempt++)); do
      sleep 0.2
      result=0
      state_write transfer_replace "$next" || result=$?
    done
  fi
  if ((result == 42)) && [ "${2:-}" = pending ]; then
    transfer_recheck conflict
    exit 0
  fi
  if ((result == 42 || result == 43)) && [ -n "${3:-}" ]; then
    current=$(transfer_read) || transfer_journal_failed
    if [[ $current = "$3"$'\t'* && $current != *$'\n'* ]]; then
      transfer_row=$current
      if ((result == 43)); then
        transfer_terminal_result "$2" "$5" "$6"
        exit 0
      fi
      return 0
    fi
  fi
  if ((result == 43)); then state_lock_hint "$STATE_FILE.lock"; fi
  ((result == 0)) || transfer_journal_failed
  transfer_row=$next
}

transfer_record() {
  local address=$1 units=$2 op=$3 status=$4 site=${5:-$SITE} owner=- group=- stamp row key terminal_key=''
  [[ $WALLET != *[$'\t\n\r']* ]] || transfer_journal_failed
  case $status in
    pending) owner=$$ ;;
    submitted) owner=$$; group=${transfer_row##*$'\t'} ;;
  esac
  stamp=$(date -u '+%Y-%m-%dT%H:%M:%SZ') || transfer_journal_failed
  printf -v key '%s\t%s\t%s\t%s\t%s' "$WALLET" "$address" "$units" "$op" "$status"
  printf -v row '%s\t%s\t%s\t%s\t%s' "$key" "$stamp" "$owner" "$site" "$group"
  if [[ $op != - && ( $status = confirmed || $status = rejected ) ]]; then terminal_key=$key; fi
  transfer_set_row "$row" "$status" "$terminal_key" "${6:-}" "$op" "$site"
  log "transfer journal: $status ($op)" || :
}

transfer_track_child() {
  local group STATE_FILE=$TRANSFER_STATE
  group=$(exec /bin/sh -c 'printf "%s" "$PPID"') || return 1
  [[ $group =~ ^[1-9][0-9]{0,9}$ ]] || return 1
  state_write transfer_replace "${transfer_row%$'\t'*}"$'\t'"$group"
}

transfer_orders() {
  local site=${1:-$SITE}
  if [ "$site" = - ]; then
    say '记录中的来源站点未知。请手动核实原订单和到账情况。' 'The original site is unknown. Manually verify the original order and whether the deposit arrived.'
  else
    say "到「我的订单」看到账和付款状态：$site/otc/status" "Check the deposit and payout status in My orders: $site/otc/status"
  fi
}

transfer_rejected() {
  say '网络拒绝了这笔转账。没有扣币，也没有扣手续费。' 'The network rejected this transfer. No coins were spent and no fee was charged.'
}

transfer_pending() {
  say '这笔转账还在等确认。下次运行脚本时会再查。' 'This transfer is still awaiting confirmation. The script will check it again next time.'
}

transfer_terminal_result() {
  if [ "$1" = confirmed ]; then
    done_line '上次转账已在链上确认。' 'Your previous transfer is confirmed on-chain.'
    show_operation "$2"
    transfer_orders "$3"
  else
    transfer_rejected
    show_operation "$2"
  fi
}

transfer_recovery_epoch() {
  local stamp=$1 window=$2 started
  if [ "$OS" = Darwin ]; then
    started=$(date -j -u -f '%Y-%m-%dT%H:%M:%SZ' "$stamp" +%s 2>/dev/null) || return 1
  else
    started=$(date -u -d "$stamp" +%s 2>/dev/null) || return 1
  fi
  printf '%s\n' "$((started + window))"
}

transfer_wallet_failed() {
  if [ "$1" = missing ]; then
    say "转账记录中的钱包文件夹不存在：$WALLET" "The recorded wallet folder is missing: $WALLET"
  else
    say "无法使用转账记录中的钱包文件夹核对转账：$WALLET" "Could not verify the transfer with the wallet at $WALLET"
  fi
  show_operation "$2"
  say '请把原钱包文件夹恢复到该路径，再重新运行脚本。转账记录已保留。' \
    'Restore the original wallet folder at that path, then run the script again. Your transfer record is still saved.'
  exit 0
}

transfer_check_legacy_processes() {
  local pattern='(^|[[:space:]/])[q]client([[:space:]]|$)' result=0
  say '这条记录由旧版脚本留下，未登记 qclient 进程组，无法自动确认原 qclient 已结束。' \
    'An older script left this record without a qclient process group. The script cannot verify that the original qclient has stopped.'
  say '先用下面的命令确认没有 qclient 进程在运行，再到原站的「我的订单」核对到账情况。' \
    'Use the command below to verify that no qclient process is running, then check for the deposit in My orders on the original site.'
  printf "pgrep -fl '%s'\n" "$pattern"
  pgrep -f "$pattern" >/dev/null || result=$?
  case $result in
    0) say '仍有 qclient 进程在运行。请等它结束，再重新运行脚本。' \
         'A qclient process is still running. Wait for it to finish and run the script again.'
       return 1 ;;
    1) ;;
    *) say '无法检查 qclient 进程。请稍后重新运行脚本。' 'Could not check for qclient processes. Run the script again later.'
       return 1 ;;
  esac
}

transfer_recheck() {
  local reason=${1:-startup} WALLET address units op status stamp owner site group extra hex
  local recovery_window=$((WAIT_SECONDS + 1800)) legacy=0 recovery_epoch now retry_at
  transfer_row=$(transfer_read) || transfer_journal_failed
  [ -n "$transfer_row" ] || return 0
  [[ $transfer_row != *$'\n'* ]] || transfer_journal_failed
  IFS=$'\t' read -r WALLET address units op status stamp owner site group extra <<< "$transfer_row"
  hex=${address#0x}
  [[ $WALLET = /* && $hex =~ ^[[:xdigit:]]+$ && -z $extra &&
     $transfer_row != *$'\t\t'* && $transfer_row != *$'\t' &&
     $stamp =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] &&
    ((${#hex} >= 9000 && ${#hex} <= 12000 && ${#hex} % 2 == 0)) &&
    uint "$units" && ((NUMBER > 0)) &&
    [[ $op = - || $op =~ ^0x[[:xdigit:]]{64}$ ]] || transfer_journal_failed
  if [[ -z $site && -z $group ]]; then site=-; group=-; legacy=1; fi
  [[ $site = - || $site =~ $origin ]] || transfer_journal_failed
  [[ $group = - || $group =~ ^[1-9][0-9]{0,9}$ ]] || transfer_journal_failed
  case $status in
    confirmed|rejected)
      transfer_terminal_result "$status" "$op" "$site"
      return 0 ;;
    pending) [ "$op" = - ] || transfer_journal_failed ;;
    submitted) [ "$op" != - ] || transfer_journal_failed ;;
    *) transfer_journal_failed ;;
  esac
  [[ $owner =~ ^[1-9][0-9]{0,9}$ ]] || transfer_journal_failed
  if [ "$status" = pending ]; then
    say "上次转账结果未明，没有操作编号。$(fmt_quil "$units") QUIL，地址 ${address:0:12}…${address: -12}，记录时间 ${stamp}（UTC）。" \
      "The previous transfer has no result or operation ID. Amount: $(fmt_quil "$units") QUIL. Address: ${address:0:12}…${address: -12}. Recorded at $stamp (UTC)."
    say '转账可能要约 20 分钟或更久才到账。' 'It can take about 20 minutes or longer for the transfer to arrive.'
    transfer_orders "$site"
  fi
  if kill -0 "$owner" 2>/dev/null; then
    if [ "$status" = submitted ]; then
      say "另一个卖币脚本正在等这笔转账（操作编号 ${op}）。" \
        "Another seller script is waiting for this transfer (operation ID $op)."
    else
      say '另一个卖币脚本正在处理转账。请到原窗口查看。' 'Another seller script is handling a transfer. Check the original window.'
    fi
    exit 0
  fi
  if [[ $group != - ]] && { kill -0 "$group" 2>/dev/null || kill -0 -- "-$group" 2>/dev/null; }; then
    say 'qclient 仍在处理上次转账。请等它结束，再重新运行脚本。' \
      'qclient is still running the previous transfer. Wait for it to finish before running the script again.'
    show_operation "$op"
    exit 0
  fi
  if [ "$status" = pending ]; then
    [ "$reason" != conflict ] || exit 0
    recovery_epoch=$(transfer_recovery_epoch "$stamp" "$recovery_window") || transfer_journal_failed
    now=$(date +%s) || transfer_journal_failed
    if ((now < recovery_epoch)); then
      if [ "$OS" = Darwin ]; then
        retry_at=$(date -u -r "$recovery_epoch" '+%Y-%m-%dT%H:%M:%SZ') || transfer_journal_failed
      else
        retry_at=$(date -u -d "@$recovery_epoch" '+%Y-%m-%dT%H:%M:%SZ') || transfer_journal_failed
      fi
      say '上一笔可能已经发出，币可能已在路上。为免重复付款，这笔暂时不能再转。' \
        'The previous transfer may already have been sent, and your coins may be on the way. To avoid paying twice, you cannot send this transfer again yet.'
      say "请到「我的订单」等它显示。如果还没显示，请在 ${retry_at}（UTC，记录后 90 分钟）之后再运行脚本。" \
        "Wait for the deposit to appear in My orders. If it still hasn't appeared by $retry_at (UTC, 90 minutes after the transfer was recorded), run the script again."
      log "transfer recovery: pending without an operation ID, retry at $retry_at UTC"
      exit 0
    fi
    if ((legacy)); then transfer_check_legacy_processes || exit 0; fi
    confirm_strict '你已到「我的订单」核对过，上次这笔没有到账吗？' 'Did you check My orders and confirm that this transfer did not arrive?' \
      'y + 回车 = 没到账，清除记录，继续下一步；只按回车 = 保留记录并退出：' \
      'y + Enter = it did not arrive, clear the record and continue; Enter only = keep the record and quit: ' || exit 0
    transfer_set_row ''
    return 0
  fi
  say "正在核对上次转账（操作编号 ${op}）…" "Checking your previous transfer (operation ID $op)…"
  [ -d "$WALLET" ] || transfer_wallet_failed missing "$op"
  check_inclusion "$op" 0 transfer
  case $RESULT in
    confirmed|rejected)
      transfer_record "$address" "$units" "$op" "$RESULT" "$site" recheck
      transfer_terminal_result "$RESULT" "$op" "$site"
      [ "$RESULT" != confirmed ] || exit 0 ;;
    unsupported) say_unsupported; exit 0 ;;
    config-error) transfer_wallet_failed config "$op" ;;
    query-error)
      show_operation "$op"
      say '暂时无法核对转账结果。请稍后重新运行脚本核对，转账记录已保留。' \
        'Could not check the transfer result. Try again later. Your transfer record is still saved.'
      exit 0 ;;
    *) transfer_pending; exit 0 ;;
  esac
}
